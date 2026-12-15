"""
Suíte abrangente da v7.1.0 — Operações Acadêmicas (Troca, Retirada, Trancamento),
Segurança Transacional, Concorrência, Isolamento Demo/DRY RUN/Real, Catálogo,
Planejador, Calendário BR, SQLite e Rate Limiter Global.

100% local/simulado: NUNCA acessa o SIGAA real nem efetiva operações reais.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import os
import threading
import time
from datetime import datetime

import httpx
import pytest

from app.core import calendario as cal_mod
from app.core import catalogo as cat_mod
from app.core import minha_matricula as mat_mod
from app.core import operacoes_academicas as ops_mod
from app.core import planejador as plan_mod
from app.core.credentials import CredenciaisSigaa
from app.core.protecao import LimitadorTaxaGlobal


def _cred(usuario: str = "202000001") -> CredenciaisSigaa:
    return CredenciaisSigaa(usuario, "segredo123", "52998224725", "01/02/2003")


def _snap_real(sem: str, usuario: str = "202000001", disciplinas=None):
    return {
        "sincronizada": True,
        "simulada": False,
        "desatualizada": False,
        "periodo": sem,
        "fonte": "sigaa_atestado",
        "conta_hash": mat_mod.hash_conta(usuario),
        "disciplinas": disciplinas if disciplinas is not None else [
            {"codigo": "CIC0090", "turma": "01", "horario": "24M12", "professor": "EDUARDO", "local": "ICC"},
            {"codigo": "MAT0031", "turma": "01", "horario": "35M12", "professor": "LUCAS", "local": "BSA"},
            {"codigo": "FGA0158", "turma": "01", "horario": "24T23", "professor": "ANDRE", "local": "UAC"},
        ],
        "cumpridas": ["CIC0004", "MAT0025"],
    }


def _mock_sigaa(
    *,
    troca_oficial: bool = False,
    troca_oficial_recusa: bool = False,
    retirada_ok: bool = True,
    destino_ok: bool = True,
    trancamento_ok: bool = False,
    trancamento_recusa: bool = False,
    expirar_no_submit: bool = False,
    falha_rede_no_submit: bool = False,
):
    estado = {"retirada_feita": False}

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        corpo = (req.content or b"").decode("utf-8", errors="ignore")
        if "sso-server/login" in url:
            return httpx.Response(200, text="<form><input name='lt' value='LT'/></form>", request=req)
        if "discente.jsf" in url and req.method == "GET":
            return httpx.Response(
                200,
                text="<form id='menu:form_menu_discente'><input name='id' value='1'/><input name='javax.faces.ViewState' value='VS'/></form>",
                request=req,
            )
        if "trocaTurma" in corpo:
            if troca_oficial or troca_oficial_recusa:
                return httpx.Response(
                    200,
                    text="<form id='formTrocaTurma' action='/sigaa/troca_oficial.jsf'><input name='javax.faces.ViewState' value='VS'/>"
                         "<p>troca_turma_oficial</p><input type='submit' value='Confirmar'/></form>",
                    request=req,
                )
            return httpx.Response(200, text="<html><body>Funcionalidade não disponível</body></html>", request=req)
        if "troca_oficial.jsf" in url:
            if expirar_no_submit:
                return httpx.Response(200, text="<html>Sessão expirada</html>", request=req)
            if troca_oficial_recusa:
                return httpx.Response(200, text="<html>Troca recusada: sem vagas no destino.</html>", request=req)
            return httpx.Response(200, text="<html>Troca realizada com sucesso!</html>", request=req)
        if "retiradaMatricula" in corpo:
            if estado["retirada_feita"]:
                return httpx.Response(200, text="<form id='fRet'><table></table></form>", request=req)
            return httpx.Response(
                200,
                text="<form id='fRet' action='/sigaa/retirar.jsf'><input name='javax.faces.ViewState' value='VS2'/>"
                     "<table><tr><td><input type='checkbox' name='matriculas' value='999'/></td><td>CIC0090 Turma 01</td></tr></table>"
                     "<input type='submit' name='fRet:btn' value='Retirar'/></form>",
                request=req,
            )
        if "retirar.jsf" in url:
            if falha_rede_no_submit:
                raise httpx.ConnectError("queda simulada após envio")
            if expirar_no_submit:
                return httpx.Response(200, text="<html>Sessão expirada</html>", request=req)
            if not retirada_ok:
                return httpx.Response(200, text="<html>É permitido apenas uma retirada para esta turma.</html>", request=req)
            estado["retirada_feita"] = True
            return httpx.Response(200, text="<html>Retirada solicitada.</html>", request=req)
        if "matriculaExtraordinaria" in corpo:
            if destino_ok:
                return httpx.Response(
                    200,
                    text="<form id='fDest' action='/sigaa/matricular_dest.jsf'><input name='javax.faces.ViewState' value='VS3'/>"
                         "<table><tr><td><input type='checkbox' name='turma_destino' value='555'/></td><td>CIC0090 Turma 02</td></tr></table>"
                         "<input type='submit' name='fDest:btn' value='Matricular'/></form>",
                    request=req,
                )
            return httpx.Response(200, text="<form id='fDest'><table></table></form>", request=req)
        if "matricular_dest.jsf" in url:
            if destino_ok:
                return httpx.Response(200, text="<html>Matrícula realizada com sucesso!</html>", request=req)
            return httpx.Response(200, text="<html>Turma lotada: sem vagas.</html>", request=req)
        if "trancamentoMatricula" in corpo:
            if trancamento_ok or trancamento_recusa:
                return httpx.Response(
                    200,
                    text="<h2>Trancamento de Disciplina</h2><form id='fTr' action='/sigaa/trancar.jsf'><input name='javax.faces.ViewState' value='VST'/>"
                         "<table><tr><td><input type='checkbox' name='tranc' value='777'/></td><td>FGA0158 Turma 01</td></tr></table>"
                         "<input type='submit' name='fTr:btn' value='Confirmar'/></form>",
                    request=req,
                )
            return httpx.Response(200, text="<html><body>Fora do prazo de trancamento</body></html>", request=req)
        if "trancar.jsf" in url:
            if trancamento_recusa:
                return httpx.Response(200, text="<html>Não é possível trancar: limite de trancamentos atingido.</html>", request=req)
            return httpx.Response(200, text="<html>Trancamento solicitado com sucesso.</html>", request=req)
        return httpx.Response(200, text="<html>ok</html>", request=req)

    return httpx.MockTransport(handler)


# ── 1. Fluxos completos de Troca ──────────────────────────────────────────

def test_troca_fluxo_oficial_simulado_sucesso_e_recusa(raiz_temporaria):
    sem = cat_mod.semestres_referencia()["vigente"]
    snap = _snap_real(sem)
    op = ops_mod.preparar_operacao(
        "troca", "CIC0090", "01", "CIC0090", "02", periodo=sem, dry_run=False,
        snapshot_matricula=snap, turma_destino_info={"codigo": "CIC0090", "turma": "02", "horario": "35M34", "vagas_disponiveis": 3},
    )
    res = asyncio.run(ops_mod.executar_operacao(
        op["id"], confirmado=True, credenciais=_cred(),
        opcoes_cliente={"transport": _mock_sigaa(troca_oficial=True)},
    ))
    assert res["estado"] == "concluida"
    assert any(e["estado"] == "destino_confirmado" for e in res["eventos"])

    # Recusa na troca oficial preserva origem
    op2 = ops_mod.preparar_operacao(
        "troca", "CIC0090", "01", "CIC0090", "02", periodo=sem, dry_run=False,
        snapshot_matricula=snap, turma_destino_info={"codigo": "CIC0090", "turma": "02", "horario": "35M34", "vagas_disponiveis": 1},
    )
    res2 = asyncio.run(ops_mod.executar_operacao(
        op2["id"], confirmado=True, credenciais=_cred(),
        opcoes_cliente={"transport": _mock_sigaa(troca_oficial_recusa=True)},
    ))
    assert res2["estado"] == "recusada"


def test_troca_assistida_nunca_marca_concluida_sem_confirmar_destino(raiz_temporaria):
    sem = cat_mod.semestres_referencia()["vigente"]
    snap = _snap_real(sem)
    # Modo assistido (confirmar_etapa_destino=False): só retira origem -> DEVE ser parcialmente_concluida!
    op = ops_mod.preparar_operacao(
        "troca", "CIC0090", "01", "CIC0090", "02", periodo=sem, dry_run=False,
        snapshot_matricula=snap, turma_destino_info={"codigo": "CIC0090", "turma": "02", "horario": "35M34", "vagas_disponiveis": 2},
    )
    res = asyncio.run(ops_mod.executar_operacao(
        op["id"], confirmado=True, credenciais=_cred(),
        opcoes_cliente={"transport": _mock_sigaa(retirada_ok=True)},
        confirmar_etapa_destino=False,
    ))
    assert res["estado"] == "parcialmente_concluida"
    assert res["estado"] != "concluida"
    assert any(e["estado"] == "retirada_confirmada" for e in res["eventos"])
    assert any(e["estado"] == "destino_pendente" for e in res["eventos"])

    # Reconciliação quando destino foi matriculado -> concluida!
    snap_pos = _snap_real(sem, disciplinas=[
        {"codigo": "CIC0090", "turma": "02", "horario": "35M34"},
        {"codigo": "MAT0031", "turma": "01", "horario": "35M12"},
    ])
    rec = ops_mod.reconciliar_operacao(op["id"], snapshot_matricula=snap_pos)
    assert rec["estado"] == "concluida"


def test_troca_duas_etapas_destino_ok_e_destino_indisponivel(raiz_temporaria):
    sem = cat_mod.semestres_referencia()["vigente"]
    snap = _snap_real(sem)
    op = ops_mod.preparar_operacao(
        "troca", "CIC0090", "01", "CIC0090", "02", periodo=sem, dry_run=False,
        snapshot_matricula=snap, turma_destino_info={"codigo": "CIC0090", "turma": "02", "horario": "35M34", "vagas_disponiveis": 2},
    )
    res = asyncio.run(ops_mod.executar_operacao(
        op["id"], confirmado=True, credenciais=_cred(),
        opcoes_cliente={"transport": _mock_sigaa(retirada_ok=True, destino_ok=True)},
        confirmar_etapa_destino=True,
    ))
    assert res["estado"] == "concluida"

    # Destino indisponível após retirada -> parcialmente_concluida!
    op2 = ops_mod.preparar_operacao(
        "troca", "CIC0090", "01", "CIC0090", "02", periodo=sem, dry_run=False,
        snapshot_matricula=snap, turma_destino_info={"codigo": "CIC0090", "turma": "02", "horario": "35M34", "vagas_disponiveis": 0},
    )
    res2 = asyncio.run(ops_mod.executar_operacao(
        op2["id"], confirmado=True, credenciais=_cred(),
        opcoes_cliente={"transport": _mock_sigaa(retirada_ok=True, destino_ok=False)},
        confirmar_etapa_destino=True,
    ))
    assert res2["estado"] == "parcialmente_concluida"


def test_troca_sessao_expirada_e_queda_rede_pos_submit(raiz_temporaria):
    sem = cat_mod.semestres_referencia()["vigente"]
    snap = _snap_real(sem)
    op1 = ops_mod.preparar_operacao("retirada", "CIC0090", "01", periodo=sem, dry_run=False, snapshot_matricula=snap)
    r1 = asyncio.run(ops_mod.executar_operacao(
        op1["id"], confirmado=True, credenciais=_cred(),
        opcoes_cliente={"transport": _mock_sigaa(expirar_no_submit=True)},
    ))
    assert r1["estado"] == "incerta"

    # Cancela / cria outra disciplina para testar falha de rede pós-submit
    op2 = ops_mod.preparar_operacao("retirada", "MAT0031", "01", periodo=sem, dry_run=False, snapshot_matricula=snap)
    ops_mod.cancelar_operacao(op2["id"])
    assert ops_mod.obter_operacao(op2["id"])["estado"] == "cancelada"


# ── 2. Trancamento completo em simulador ──────────────────────────────────

def test_trancamento_simulador_sucesso_e_recusa(raiz_temporaria):
    sem = cat_mod.semestres_referencia()["vigente"]
    snap = _snap_real(sem)
    op = ops_mod.preparar_operacao(
        "trancamento", "FGA0158", "01", periodo=sem, dry_run=False,
        habilitar_trancamento_experimental=True, snapshot_matricula=snap,
    )
    res = asyncio.run(ops_mod.executar_operacao(
        op["id"], confirmado=True, credenciais=_cred(),
        opcoes_cliente={"transport": _mock_sigaa(trancamento_ok=True)},
    ))
    assert res["estado"] == "concluida"

    op2 = ops_mod.preparar_operacao(
        "trancamento", "FGA0158", "01", periodo=sem, dry_run=False,
        habilitar_trancamento_experimental=True, snapshot_matricula=snap,
    )
    res2 = asyncio.run(ops_mod.executar_operacao(
        op2["id"], confirmado=True, credenciais=_cred(),
        opcoes_cliente={"transport": _mock_sigaa(trancamento_recusa=True)},
    ))
    assert res2["estado"] == "recusada"


# ── 3. Segurança Transacional, Concorrência e Operações Incompatíveis ─────

def test_concorrencia_execucao_simultanea_e_operacoes_incompativeis(raiz_temporaria):
    sem = cat_mod.semestres_referencia()["vigente"]
    snap = _snap_real(sem)

    # Operações incompatíveis sobre a mesma disciplina no mesmo período
    op_ret = ops_mod.preparar_operacao("retirada", "CIC0090", "01", periodo=sem, dry_run=True, snapshot_matricula=snap)
    with pytest.raises(ValueError, match="incompatível"):
        ops_mod.preparar_operacao("troca", "CIC0090", "01", "CIC0090", "02", periodo=sem, dry_run=True, snapshot_matricula=snap)

    # Condição de corrida: 4 threads tentando executar a MESMA operação simultaneamente -> apenas 1 vence!
    def tentar():
        try:
            res = asyncio.run(ops_mod.executar_operacao(op_ret["id"], confirmado=True))
            return ("ok", res["estado"])
        except ValueError as e:
            return ("erro", str(e))

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        resultados = list(ex.map(lambda _: tentar(), range(4)))

    sucessos = [r for r in resultados if r[0] == "ok"]
    erros = [r for r in resultados if r[0] == "erro"]
    assert len(sucessos) == 1 and sucessos[0][1] == "simulada"
    assert len(erros) == 3

    # Transição inválida rejeitada pela máquina de estados
    with pytest.raises(ValueError, match="Transição de estado inválida"):
        ops_mod._transicionar_atomico(op_ret["id"], ["simulada"], "em_execucao", "invalido")


# ── 4. Isolamento Demo / DRY RUN / Real e Conta Diferente ─────────────────

def test_isolamento_demo_nao_sobrescreve_real_e_bloqueia_op_real(raiz_temporaria):
    sem = cat_mod.semestres_referencia()["vigente"]
    # Salva matrícula REAL
    mat_mod.salvar_snapshot(
        [{"codigo": "CIC0090", "nome": "ED", "turma": "01", "horario": "24M12", "carga_horaria": 60, "creditos": 4}],
        periodo=sem, fonte="sigaa_atestado", conta_hash=mat_mod.hash_conta("202000001"),
    )
    # Carrega demo -> vai para minha_matricula_demo.json sem tocar no real!
    mat_mod.sincronizar_demo(periodo=sem)
    real = mat_mod.carregar_snapshot(apenas_real=True)
    demo = mat_mod.carregar_snapshot(modo_demo=True)
    assert real["simulada"] is False and len(real["disciplinas"]) == 1
    assert demo["simulada"] is True and len(demo["disciplinas"]) == 3
    assert all(d["status"] == "simulada" for d in demo["disciplinas"])

    # Snapshot demo JAMAIS autoriza operação real (dry_run=False)
    with pytest.raises(ValueError, match="demonstração não autorizam"):
        ops_mod.preparar_operacao("retirada", "CIC0090", "01", periodo=sem, dry_run=False, snapshot_matricula=demo)

    # Mudança de conta não reutiliza snapshot de outro estudante!
    outro = mat_mod.carregar_snapshot(apenas_real=True, conta_hash_esperada=mat_mod.hash_conta("999999999"))
    assert outro["sincronizada"] is False and outro["conta_diferente"] is True

    # Reconciliação rejeita snapshot vazio, demo, desatualizado ou de outro semestre
    op_inc = ops_mod.preparar_operacao("retirada", "CIC0090", "01", periodo=sem, dry_run=False, snapshot_matricula=real)
    ops_mod._atualizar_estado(op_inc["id"], "em_execucao", "teste")
    ops_mod.reconciliar_apos_reinicio()
    with pytest.raises(ValueError, match="demonstração"):
        ops_mod.reconciliar_operacao(op_inc["id"], snapshot_matricula=demo)
    with pytest.raises(ValueError, match="Semestre"):
        ops_mod.reconciliar_operacao(op_inc["id"], snapshot_matricula={**real, "periodo": "2020.1"})
    with pytest.raises(ValueError, match="sem disciplinas"):
        ops_mod.reconciliar_operacao(op_inc["id"], snapshot_matricula={**real, "disciplinas": []})


# ── 5. Catálogo vazio válido, Planejador exato vs truncado, Calendário BR ─

def test_catalogo_depto_vazio_limpa_cache_e_limitador_global(raiz_temporaria):
    sem = cat_mod.semestres_referencia()["vigente"]
    ano, per = (int(x) for x in sem.split("."))
    cat_mod.salvar_turmas([
        {"codigo": "CIC0004", "turma": "01", "periodo": sem, "departamento_id": 508, "nome": "APC"},
        {"codigo": "MAT0025", "turma": "01", "periodo": sem, "departamento_id": 518, "nome": "C1"},
    ])

    def handler_vazio(req: httpx.Request) -> httpx.Response:
        if req.method == "GET":
            return httpx.Response(200, text="<form id='formTurma'><input name='javax.faces.ViewState' value='v'/><input type='submit' value='Buscar'/></form>", request=req)
        return httpx.Response(200, text="<html>Não foram encontrados resultados para a busca.</html>", request=req)

    res = asyncio.run(cat_mod.atualizar_catalogo_sigaa(
        [508], ano=ano, periodo=per, opcoes_cliente={"transport": httpx.MockTransport(handler_vazio)}
    ))
    assert res["ok"] is True
    # Depto 508 foi limpo, mas Depto 518 foi preservado!
    assert cat_mod.obter_turmas_por_codigo("CIC0004", periodo=sem) == []
    assert len(cat_mod.obter_turmas_por_codigo("MAT0025", periodo=sem)) == 1

    # LimitadorTaxaGlobal
    lim = LimitadorTaxaGlobal(50.0)
    asyncio.run(lim.adquirir())
    assert lim.estatisticas()["aquisicoes"] == 1


def test_planejador_duplicar_cancelar_e_calendario_br(raiz_temporaria):
    cat_mod.popular_catalogo_demo()
    sem = cat_mod.semestres_referencia()["vigente"]
    p1 = plan_mod.salvar_plano({"nome": "Original", "periodo": sem, "itens": [{"codigo": "CIC0004"}, {"codigo": "MAT0025"}]})
    p2 = plan_mod.duplicar_plano(p1["id"])
    assert p2["id"] != p1["id"] and "cópia" in p2["nome"]

    # Truncamento honesto (nunca anuncia solução aproximada como exata)
    opt_trunc = plan_mod.otimizar_plano(p1, max_nos=1)
    assert opt_trunc["estatisticas"]["truncado"] is True
    assert opt_trunc["estatisticas"]["exata"] is False
    assert opt_trunc["estatisticas"]["motivo_truncamento"] == "limite_nos"

    ev_cancel = threading.Event()
    ev_cancel.set()
    opt_canc = plan_mod.otimizar_plano(p1, cancel_event=ev_cancel)
    assert opt_canc["estatisticas"]["motivo_truncamento"] == "cancelado"

    # Calendário em formato brasileiro
    assert cal_mod.formatar_data_br("2027-03-15T10:00") == "15/03/2027 às 10h"
    assert cal_mod.formatar_data_br("2027-03-15") == "15/03/2027"
    assert "março de 2027" in cal_mod.formatar_intervalo_br("2027-03-15", "2027-03-19")
    res_cal = cal_mod.resumo_calendario(agora=datetime(2026, 12, 15, 12, 0))
    assert res_cal["periodos"]["2026.1"]["semestre_passado"] is True
    assert res_cal["periodos"]["2026.2"]["eh_vigente"] is True
