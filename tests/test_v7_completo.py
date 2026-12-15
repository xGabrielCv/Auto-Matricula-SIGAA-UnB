"""
Suíte completa de validação da versão 7.0.0 do SIGAA Sniper.

Cobre todos os módulos novos e todos os cenários obrigatórios (seção 17),
100% offline usando SIGAA simulado (`httpx.MockTransport`) e diretórios temporários.
"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import threading
import time
from datetime import datetime

import httpx
import pytest

from app.core import benchmarks as bench_mod
from app.core import calendario as cal_mod
from app.core import catalogo as cat_mod
from app.core import config as cfg_mod
from app.core import eventos as ev_mod
from app.core import historico as hist_mod
from app.core import horarios as hor_mod
from app.core import minha_matricula as mat_mod
from app.core import operacoes_academicas as ops_mod
from app.core import planejador as plan_mod
from app.core import requisitos as req_mod
from app.core.credentials import CredenciaisSigaa
from app.core.resource_monitor import MonitorRecursos
from app.web.estado import EstadoWeb
from app.web.server import ServidorWeb

H = {"X-Requested-With": "SIGAA-Sniper"}


# ── 1. Barramento de Eventos ──────────────────────────────────────────────

def test_barramento_eventos_dedup_e_isolamento():
    bus = ev_mod.BarramentoEventos()
    recebidos = []

    def assinante_bom(ev):
        recebidos.append((ev.tipo, ev.dados))

    def assinante_quebrado(_ev):
        raise RuntimeError("falha proposital")

    bus.assinar("vaga", assinante_quebrado)
    bus.assinar("vaga", assinante_bom)

    e1 = bus.publicar("vaga", {"codigo": "CIC0004"}, chave_dedup="CIC0004-01", janela_dedup_seg=5.0)
    e2 = bus.publicar("vaga", {"codigo": "CIC0004"}, chave_dedup="CIC0004-01", janela_dedup_seg=5.0)
    assert e1 is not None and e2 is None
    assert len(recebidos) == 1
    st = bus.estatisticas()
    assert st["deduplicados"] == 1 and st["erros_assinantes"] == 1


# ── 2. Horários 105-bit e Grade Semanal ───────────────────────────────────

def test_horarios_bitmask_merge_e_conflitos():
    assert hor_mod.chocam("24M12", "4M23") is True
    assert hor_mod.chocam("24M12", "35M12") is False
    # M5 (12:00-12:55) + T1 (12:55-13:50) devem fundir em um bloco contínuo
    assert "12:00-13:50" in hor_mod.humano("2M5 2T1")
    # Janela entre M12 (08:00-09:50) e T23 (14:00-15:50) na segunda
    met = hor_mod.metricas_mascara(hor_mod.para_mascara("2M12 2T23"))
    assert met["dias_campus"] == 1
    assert met["janelas_min"] == (14 * 60) - (9 * 60 + 50)
    grade = hor_mod.montar_grade_semanal([
        {"codigo": "CIC0004", "turma": "01", "horario": "24M12", "status": "confirmada"},
        {"codigo": "MAT0025", "turma": "01", "horario": "24M23", "status": "planejada"},
    ])
    assert len(grade["conflitos"]) == 1
    assert "CIC0004-01" in grade["conflitos"][0]["descricao"]


# ── 3. Requisitos (Pré-requisito, Co-requisito, Equivalência) ─────────────

def test_requisitos_booleano_e_fallback_conservador():
    r_ok = req_mod.analisar_requisito("( ( MAT0025 E CIC0004 ) OU FGA0157 )", ["FGA0157"])
    assert r_ok["atendido"] is True and r_ok["parse_ok"] is True

    r_falta = req_mod.analisar_requisito("( MAT0025 E CIC0004 )", ["MAT0025"])
    assert r_falta["atendido"] is False and r_falta["faltantes"] == ["CIC0004"]

    # Co-requisito pendente vs atendido
    elig_nao = req_mod.verificar_elegibilidade("ENE0068", corequisitos="ENE0069", cumpridas=[], cursando_ou_planejadas=["ENE0068"])
    assert elig_nao["elegivel"] is False
    elig_sim = req_mod.verificar_elegibilidade("ENE0068", corequisitos="ENE0069", cumpridas=[], cursando_ou_planejadas=["ENE0068", "ENE0069"])
    assert elig_sim["elegivel"] is True

    # Malformada -> fallback conservador exige todos os códigos
    r_mal = req_mod.analisar_requisito("CIC0004 (( MAT0025", ["CIC0004"])
    assert r_mal["parse_ok"] is False and r_mal["atendido"] is False


# ── 4. Catálogo: Cache, Indisponível, Desatualizado, Interrompido ─────────

def test_catalogo_parser_busca_indisponivel_desatualizado_e_cancelado(raiz_temporaria):
    html_pub = """
    <div id="turmasAbertas"><table class="listagem"><tbody>
      <tr class="agrupador"><td colspan="8">CIC0004 - ALGORITMOS E PROGRAMACAO</td></tr>
      <tr class="linhaPar"><td>01</td><td>2026.2</td><td>PROF A (60h)</td><td>24M12</td><td></td><td>40</td><td>35</td><td>ICC Norte</td></tr>
      <tr class="linhaImpar"><td>02</td><td>2026.2</td><td>PROF B (60h)</td><td>35T23</td><td></td><td>30</td><td>35</td><td>PAT AT-01</td></tr>
    </tbody></table></div>
    """
    turmas = cat_mod.parse_turmas_publicas(html_pub, 508, "CIC", "2026.2")
    assert len(turmas) == 2
    t1 = next(t for t in turmas if t["turma"] == "01")
    t2 = next(t for t in turmas if t["turma"] == "02")
    assert t1["vagas_disponiveis"] == 5 and t1["status_vagas"] == "normal"
    # Ocupadas > ofertadas nunca vira vaga negativa
    assert t2["vagas_disponiveis"] == 0 and t2["status_vagas"] == "sobrelotada"

    cat_mod.salvar_turmas(turmas)
    # Busca normalizada sem zeros à esquerda ('cic4' acha 'CIC0004')
    res = cat_mod.buscar_catalogo(q="cic4", apenas_com_vagas=True)
    assert res["total"] == 1 and res["itens"][0]["turma"] == "01"
    assert res["itens"][0]["vagas_em_cache"] is True

    # Catálogo desatualizado (TTL negativo/zero)
    st_antigo = cat_mod.status_catalogo(ttl_horas=-1)
    assert st_antigo["obsoleto"] is True

    # Catálogo indisponível (erro 503): preserva a última versão válida!
    def handler_503(req: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="Indisponível", request=req)

    res_err = asyncio.run(cat_mod.atualizar_catalogo_sigaa(
        [508], ano=2026, periodo=2, opcoes_cliente={"transport": httpx.MockTransport(handler_503)}
    ))
    assert res_err["ok"] is False and len(res_err["erros"]) == 1
    assert cat_mod.status_catalogo()["total_turmas"] == 2  # preservado!

    # Atualização interrompida via stop_event
    ev_stop = threading.Event()
    ev_stop.set()
    res_cancel = asyncio.run(cat_mod.atualizar_catalogo_sigaa(
        [508, 518], ano=2026, periodo=2, stop_event=ev_stop,
        opcoes_cliente={"transport": httpx.MockTransport(handler_503)},
    ))
    assert res_cancel["cancelado"] is True


# ── 5. Minha Matrícula (Sincronização, Credencial Inválida, Estados) ──────

def test_minha_matricula_sync_e_estados(raiz_temporaria):
    html_atestado = """
    <html><body><table>
      <tr><td>CIC0090</td><td>ESTRUTURAS DE DADOS Docente: EDUARDO Tipo: PRESENCIAL Local: ICC Sul</td><td>01</td><td>MATRICULADO</td><td>24M12 (10/08/2026 - 14/12/2026)</td></tr>
      <tr><td>MAT0025</td><td>CALCULO 1 Local: BSA</td><td>02</td><td>INDEFERIDA</td><td>35M12</td></tr>
    </table></body></html>
    """
    itens = mat_mod.parse_atestado_matricula(html_atestado, periodo_padrao="2026.2")
    assert len(itens) == 1 and itens[0]["codigo"] == "CIC0090"

    # Credencial inválida (SIGAA recusa login)
    def handler_recusa(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<form><input name='lt' value='x'/></form><div>Credenciais inválidas</div>", request=req)

    with pytest.raises(RuntimeError, match="Login recusado"):
        asyncio.run(mat_mod.sincronizar_com_sigaa(
            CredenciaisSigaa("202000001", "errada", "52998224725", "01/02/2003"),
            opcoes_cliente={"transport": httpx.MockTransport(handler_recusa)},
        ))

    # Demo + visão consolidada diferenciando estados e sobreposições
    mat_mod.sincronizar_demo(periodo=cat_mod.semestres_referencia()["vigente"])
    vis = mat_mod.visao_consolidada(
        disciplinas_monitoradas=[cfg_mod.Disciplina("CIC0090", "02", 508, horario="24M12")],
        disciplinas_planejadas=[{"codigo": "CIC0097", "turma": "01", "horario": "24T23"}],
    )
    assert vis["snapshot"]["sincronizada"] is True
    assert len(vis["sobreposicoes_codigo"]) == 1
    assert len(vis["grade_completa"]["conflitos"]) >= 1
    for chave_estado in ("confirmada", "planejada", "monitorada", "pendente", "desatualizada", "incerta"):
        assert chave_estado in vis["legenda_estados"]


# ── 6. Planejamento Acadêmico (Otimizador Bitmask + Motor) ────────────────

def test_planejador_otimizador_prerequisitos_choques_e_conversao(raiz_temporaria):
    cat_mod.popular_catalogo_demo()
    sem = cat_mod.semestres_referencia()["vigente"]

    plano = plan_mod.salvar_plano({
        "nome": "Plano Teste 7.0",
        "periodo": sem,
        "itens": [
            {"codigo": "CIC0090", "turmas_principais": ["01"], "turmas_alternativas": ["02"], "prioridade": "alta", "obrigatoria": True},
            {"codigo": "FGA0158", "turmas_principais": ["01"], "turmas_alternativas": ["02"], "prioridade": "normal", "obrigatoria": False},
            {"codigo": "MAT0026", "turmas_principais": ["01"], "prioridade": "normal", "obrigatoria": False, "prerequisitos": "MAT0025"},
            {"codigo": "ENE0068", "turmas_principais": ["04"], "prioridade": "baixa", "obrigatoria": False, "corequisitos": "ENE0069"},
        ],
        "preferencias": {
            "professores_preferidos": ["EDUARDO"],
            "carga_max_creditos": 16,
            "respeitar_prerequisitos": True,
            "minimizar_dias": True,
            "minimizar_janelas": True,
        },
    })

    # Sem MAT0025 cumprida -> MAT0026 bloqueada por pré-requisito; ENE0068 sem ENE0069 não pode ser escolhida (co-requisito!)
    opt = plan_mod.otimizar_plano(plano, grade_fixa=[], cumpridas=["CIC0004"])
    assert "MAT0026" in opt["bloqueadas"]
    assert len(opt["solucoes"]) >= 1
    codigos_top = {e["codigo"] for e in opt["solucoes"][0]["escolhidas"]}
    assert "CIC0090" in codigos_top
    assert "ENE0068" not in codigos_top  # co-requisito ENE0069 pendente!

    # Export / Import + rejeição de credenciais escondidas
    exported = plan_mod.exportar_plano_json(plano["id"])
    importado = plan_mod.importar_plano_json(exported)
    assert importado["id"] != plano["id"]
    with pytest.raises(ValueError, match="sensíveis"):
        plan_mod.importar_plano_json(json.dumps({"nome": "x", "itens": [], "senha": "123"}))

    # Conversão para o motor ignora disciplina já matriculada
    conv = plan_mod.converter_plano_para_motor(
        plano,
        solucao_escolhida=opt["solucoes"][0],
        matriculadas=[{"codigo": "CIC0090", "turma": "01"}],
    )
    assert "CIC0090" in conv["ignoradas_ja_matriculadas"]
    assert all(d.codigo != "CIC0090" for d in conv["disciplinas"])


# ── 7. Calendário Acadêmico UnB & .ics ────────────────────────────────────

def test_calendario_saa_revisao_e_ics(raiz_temporaria):
    html_saa = """
    <html><body>
      <a href="https://saa.unb.br/wp-content/uploads/2026/12/2027_1_Calend_Mat_Grad_15_12_2026.pdf">Cal</a>
      <p>2027.1: 15/03 a 10/07/2027 (100 dias letivos)</p>
    </body></html>
    """
    cli = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, text=html_saa, request=req)))
    res = cal_mod.atualizar_calendario_saa(cliente=cli)
    assert res["documentos"] == 1
    assert cal_mod.carregar_calendario()["periodos"]["2027.1"]["conferido"] is False

    cal_mod.confirmar_revisao_calendario("2027.1")
    assert cal_mod.carregar_calendario()["periodos"]["2027.1"]["conferido"] is True

    ics = cal_mod.exportar_ics("2027.1")
    assert "BEGIN:VCALENDAR" in ics and "BEGIN:VEVENT" in ics and "END:VCALENDAR" in ics


# ── 8. Operações Acadêmicas Transacionais (Troca, Retirada, Trancamento) ──

def test_operacoes_academicas_seguranca_transacional_completa(raiz_temporaria):
    sem = cat_mod.semestres_referencia()["vigente"]
    cat_mod.popular_catalogo_demo(periodo=sem)
    mat_mod.sincronizar_demo(periodo=sem)

    # 8.1 Semestre incorreto bloqueado
    with pytest.raises(ValueError, match="Semestre informado"):
        ops_mod.preparar_operacao("retirada", "CIC0090", "01", periodo="2020.1")

    # 8.2 Disciplina inexistente em Minha Matrícula bloqueada
    with pytest.raises(ValueError, match="não consta"):
        ops_mod.preparar_operacao("retirada", "ZZZ9999", "01", periodo=sem)

    # 8.3 Trancamento desabilitado por padrão
    with pytest.raises(ValueError, match="DESABILITADO"):
        ops_mod.preparar_operacao("trancamento", "CIC0090", "01", periodo=sem, habilitar_trancamento_experimental=False)

    # 8.4 Troca com choque de horário contra outra disciplina matriculada bloqueada
    # Em demo: MAT0031 T01 é 35M12; tentar trocar CIC0090 T01 por algo em 35M12 deve bloquear!
    with pytest.raises(ValueError, match="Choque de horário"):
        ops_mod.preparar_operacao(
            "troca", "CIC0090", "01", "CIC0090", "99", periodo=sem,
            turma_destino_info={"codigo": "CIC0090", "turma": "99", "horario": "35M12", "vagas_disponiveis": 2},
        )

    # 8.5 Preparação válida + proteção contra duplicação + DRY RUN seguro
    op = ops_mod.preparar_operacao("troca", "CIC0090", "01", "CIC0090", "02", periodo=sem, dry_run=True)
    assert op["estado"] == "aguardando_confirmacao" and op["dry_run"] is True
    with pytest.raises(ValueError, match="duplicada"):
        ops_mod.preparar_operacao("troca", "CIC0090", "01", "CIC0090", "02", periodo=sem, dry_run=True)
    # Sem consentimento falha
    with pytest.raises(ValueError, match="Consentimento"):
        asyncio.run(ops_mod.executar_operacao(op["id"], confirmado=False))
    # Com consentimento em DRY RUN -> simulada (nenhum POST real!)
    op_sim = asyncio.run(ops_mod.executar_operacao(op["id"], confirmado=True))
    assert op_sim["estado"] == "simulada"

    # 8.6 Retirada real recusada pelo SIGAA ("apenas uma retirada")
    snap_real = {
        "sincronizada": True, "simulada": False, "desatualizada": False, "periodo": sem,
        "fonte": "sigaa_atestado", "conta_hash": mat_mod.hash_conta("202000001"),
        "disciplinas": [
            {"codigo": "CIC0090", "turma": "01", "horario": "24M12"},
            {"codigo": "MAT0031", "turma": "01", "horario": "35M12"},
            {"codigo": "FGA0158", "turma": "01", "horario": "24T23"},
        ],
        "cumpridas": ["CIC0004", "MAT0025"],
    }
    op_ret = ops_mod.preparar_operacao("retirada", "CIC0090", "01", periodo=sem, dry_run=False, snapshot_matricula=snap_real)

    def handler_ret_recusada(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        corpo = (req.content or b"").decode("utf-8", errors="ignore")
        if "sso-server/login" in url:
            return httpx.Response(200, text="<form><input name='lt' value='LT'/></form>", request=req)
        if "discente.jsf" in url and req.method == "GET":
            return httpx.Response(200, text="<form id='menu:form_menu_discente'><input name='id' value='1'/><input name='javax.faces.ViewState' value='VS'/></form>", request=req)
        if "retiradaMatricula" in corpo:
            return httpx.Response(
                200,
                text="<form id='fRet' action='/sigaa/retirar.jsf'><input name='javax.faces.ViewState' value='VS2'/>"
                     "<table><tr><td><input type='checkbox' name='matriculas' value='999'/></td><td>CIC0090 Turma 01</td></tr></table>"
                     "<input type='submit' name='fRet:cmdButtonRetirarDisciplina' value='Retirar'/></form>",
                request=req,
            )
        return httpx.Response(200, text="<html><body>É permitido apenas uma retirada para esta turma.</body></html>", request=req)

    res_rec = asyncio.run(ops_mod.executar_operacao(
        op_ret["id"], confirmado=True,
        credenciais=CredenciaisSigaa("202000001", "segredo", "52998224725", "01/02/2003"),
        opcoes_cliente={"transport": httpx.MockTransport(handler_ret_recusada)},
    ))
    assert res_rec["estado"] == "recusada"

    # 8.7 Troca/retirada interrompida após submit -> estado INCERTO + crash recovery nunca reenvia
    op_crash = ops_mod.preparar_operacao("retirada", "MAT0031", "01", periodo=sem, dry_run=False, snapshot_matricula=snap_real)
    ops_mod._atualizar_estado(op_crash["id"], "em_execucao", "Simulando queda abrupta do app")
    qtd_rec = ops_mod.reconciliar_apos_reinicio()
    assert qtd_rec == 1
    op_pos = ops_mod.obter_operacao(op_crash["id"])
    assert op_pos["estado"] == "incerta"
    # Tentar executar novamente uma operação incerta é bloqueado!
    with pytest.raises(ValueError, match="não pode ser"):
        asyncio.run(ops_mod.executar_operacao(op_crash["id"], confirmado=True, credenciais=CredenciaisSigaa("202000001", "segredo", "52998224725", "01/02/2003")))
    # Reconciliar com snapshot real onde MAT0031 já saiu -> concluida
    rec = ops_mod.reconciliar_operacao(
        op_crash["id"],
        snapshot_matricula={
            "sincronizada": True, "simulada": False, "desatualizada": False, "periodo": sem,
            "fonte": "sigaa_atestado", "conta_hash": mat_mod.hash_conta("202000001"),
            "disciplinas": [{"codigo": "CIC0090", "turma": "01"}],
        },
    )
    assert rec["estado"] == "concluida"

    # 8.8 Trancamento experimental fail-closed quando tela indisponível
    op_tr = ops_mod.preparar_operacao(
        "trancamento", "FGA0158", "01", periodo=sem, dry_run=False,
        habilitar_trancamento_experimental=True, snapshot_matricula=snap_real,
    )
    res_tr = asyncio.run(ops_mod.executar_operacao(
        op_tr["id"], confirmado=True,
        credenciais=CredenciaisSigaa("202000001", "segredo", "52998224725", "01/02/2003"),
        opcoes_cliente={"transport": httpx.MockTransport(handler_ret_recusada)},
    ))
    assert res_tr["estado"] == "recusada"


# ── 9. Monitoramento Real & Central de Benchmarks ─────────────────────────

def test_monitor_recursos_e_benchmarks_cancelamento_e_comparacao(raiz_temporaria):
    mon = MonitorRecursos()
    a1 = mon.amostrar()
    time.sleep(0.06)
    a2 = mon.amostrar()
    assert a2["motor"]["em_execucao"] is False
    assert a2["app"]["threads"] >= 1
    assert "armazenamento" in a2

    # Benchmark padrão/rápido + comparativo de arquiteturas
    res = bench_mod.executar_benchmark(
        perfil="personalizado",
        cenarios_custom=["repouso", "processamento_html", "indisponibilidade", "dry_run_seguranca", "comparativo_arquiteturas"],
        config_extra={"amostras_html": 15},
    )
    assert res["status"] == "concluido"
    assert res["resultados"]["dry_run_seguranca"]["metricas"]["confirmacoes_reais_enviadas"] == 0
    assert res["resultados"]["comparativo_arquiteturas"]["metricas"]["selenium"]["executado"] is False

    # Comparação com baseline v6.2.0
    comp = bench_mod.comparar_benchmarks("baseline-v6.2.0", res["id"])
    assert len(comp["linhas"]) >= 3

    # Exportação CSV / JSON
    csv_b, tipo_csv, _ = bench_mod.exportar_benchmarks("csv", res["id"])
    assert "text/csv" in tipo_csv and b"dry_run_seguranca" in csv_b
    json_b, _, _ = bench_mod.exportar_benchmarks("json", res["id"])
    assert res["id"].encode() in json_b

    # Benchmark cancelado com segurança
    stop = threading.Event()
    stop.set()
    res_c = bench_mod.executar_benchmark(perfil="rapido", stop_event=stop)
    assert res_c["status"] == "cancelado"


# ── 10. Migração v6.x (v3) -> v7.0 (v4) e Histórico Corrompido ────────────

def test_migracao_v3_para_v4_e_historico_corrompido(raiz_temporaria):
    pasta_cfg = os.path.join(raiz_temporaria, "config")
    os.makedirs(pasta_cfg, exist_ok=True)
    with open(os.path.join(pasta_cfg, "settings.json"), "w", encoding="utf-8") as f:
        json.dump({"versao": 3, "modo": "matricula", "num_workers": 12, "headless": True, "dry_run": True}, f)

    migrado = cfg_mod.carregar_settings()
    assert migrado["versao"] == 4
    assert migrado["modo"] == "matricula" and migrado["num_workers"] == 12
    assert "headless" not in migrado
    assert "catalogo" in migrado and "academico" in migrado and "desempenho" in migrado
    assert os.path.exists(os.path.join(pasta_cfg, "settings.v3.backup.json"))

    # Histórico corrompido -> quarentena + recriação limpa
    arq_hist = hist_mod.caminho_banco()
    os.makedirs(os.path.dirname(arq_hist), exist_ok=True)
    with open(arq_hist, "wb") as f:
        f.write(b"nao-e-um-banco-sqlite-valido-1234567890")
    assert hist_mod.listar_execucoes() == []
    corrompidos = [n for n in os.listdir(os.path.dirname(arq_hist)) if "corrompido" in n]
    assert len(corrompidos) >= 1


# ── 11. API Web v7.0 End-to-End ───────────────────────────────────────────

def test_web_api_v7_rotas_e_seguranca(raiz_temporaria):
    estado = EstadoWeb()
    srv = ServidorWeb(estado, host="127.0.0.1", porta=0)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        base = f"http://127.0.0.1:{srv.porta}"
        with httpx.Client(base_url=base, follow_redirects=False) as cli:
            r0 = cli.get(f"/?chave={srv.chave}")
            assert r0.status_code == 303
            # Aceita aviso legal
            av = cli.get("/api/aviso-legal", headers=H).json()
            confs = {c["chave"]: True for c in av["confirmacoes"]}
            assert cli.post("/api/aviso-legal/aceitar", headers=H, json={"confirmacoes": confs}).status_code == 200

            # Estático v7.js acessível com CSP estrita
            rv7 = cli.get("/static/v7.js")
            assert rv7.status_code == 200 and "SniperV7Bridge" in rv7.text
            assert "script-src 'self'" in rv7.headers.get("Content-Security-Policy", "")

            # Catálogo demo + busca + adicionar ao monitoramento
            assert cli.post("/api/catalogo/demo", headers=H, json={}).status_code == 200
            rcat = cli.get("/api/catalogo?q=CIC0004", headers=H).json()
            assert rcat["total"] >= 1
            radd = cli.post("/api/catalogo/adicionar", headers=H, json={"turmas": rcat["itens"][:2]}).json()
            assert radd["ok"] is True and len(radd["adicionadas"]) == 2

            # Minha matrícula demo
            rmat = cli.post("/api/minha-matricula/sincronizar", headers=H, json={"demo": True}).json()
            assert rmat["ok"] is True and rmat["quantidade"] >= 1

            # Operação acadêmica exige 409 precisa_confirmar antes de executar!
            rprep = cli.post("/api/academico/operacoes/preparar", headers=H, json={
                "tipo": "retirada", "codigo_origem": "CIC0090", "turma_origem": "01", "dry_run": True,
            }).json()
            op_id = rprep["operacao"]["id"]
            r409 = cli.post(f"/api/academico/operacoes/{op_id}/executar", headers=H, json={})
            assert r409.status_code == 409 and r409.json()["precisa_confirmar"] is True
            r200 = cli.post(f"/api/academico/operacoes/{op_id}/executar", headers=H, json={"confirmado": True})
            assert r200.status_code == 200 and r200.json()["operacao"]["estado"] == "simulada"

            # Planejamento + otimização
            rplan = cli.post("/api/planejador/planos", headers=H, json={
                "nome": "Plano Web", "itens": [{"codigo": "CIC0097", "prioridade": "alta"}],
            }).json()
            ropt = cli.post("/api/planejador/otimizar", headers=H, json={"plano_id": rplan["plano"]["id"]}).json()
            assert ropt["ok"] is True

            # Calendário + download .ics
            rcal = cli.get("/api/calendario", headers=H).json()
            assert "semestre_vigente" in rcal
            rics = cli.get("/api/calendario/exportar.ics", headers=H)
            assert rics.status_code == 200 and "BEGIN:VCALENDAR" in rics.text

            # Desempenho + Benchmark síncrono + export CSV
            rrec = cli.get("/api/desempenho/recursos", headers=H).json()
            assert "app" in rrec and "motor" in rrec
            rb = cli.post("/api/benchmarks/iniciar", headers=H, json={
                "perfil": "personalizado", "cenarios": ["dry_run_seguranca", "indisponibilidade"], "sincrono": True,
            }).json()
            assert rb["ok"] is True and rb["resultado"]["status"] == "concluido"
            rcsv = cli.get("/api/benchmarks/exportar?formato=csv", headers=H)
            assert rcsv.status_code == 200 and "dry_run_seguranca" in rcsv.text
    finally:
        srv.shutdown()
        srv.server_close()
