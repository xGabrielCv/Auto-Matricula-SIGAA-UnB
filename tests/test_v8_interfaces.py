"""8.0: opções únicas para as três interfaces, avisos, comandos do Telegram e menus por teclado."""
from __future__ import annotations

import asyncio
from datetime import datetime

import httpx
import pytest

from app.core.config import PADROES_SETTINGS, carregar_settings, salvar_settings, validar_settings
from app.core.esquema import ESQUEMA, OPCOES, SECOES_OPCOES, aplicar_opcoes, valor_opcao
from app.dashboard.metrics import ColetorMetricas
from app.terminal import menu, teclado
from tests.test_web_api import H, aceitar, web  # noqa: F401 (fixture reaproveitada)


# ── Opções: a mesma lista em todo lugar ───────────────────────────────────

def test_toda_opcao_tem_padrao_valido_e_secao():
    novos, problemas = aplicar_opcoes(PADROES_SETTINGS, {o.chave: valor_opcao(PADROES_SETTINGS, o.chave) for o in OPCOES})
    assert problemas == [] and novos == PADROES_SETTINGS and validar_settings(novos) == []
    assert all(o.secao in SECOES_OPCOES for o in OPCOES)
    assert all(o.chave in ESQUEMA for o in OPCOES if o.tipo in ("inteiro", "numero"))


@pytest.mark.parametrize("chave,valor", [("limite_matriculas", "-1"), ("limite_matriculas", "abc"), ("abertura.modo", "outro"),
                                         ("notificacoes.silencio.inicio", "25:00"), ("protecao.limite_req_por_seg", "9999")])
def test_opcao_invalida_e_recusada_sem_mudar_nada(chave, valor):
    novos, problemas = aplicar_opcoes(PADROES_SETTINGS, {chave: valor})
    assert len(problemas) == 1 and novos == PADROES_SETTINGS


def test_web_le_e_grava_as_opcoes_sem_perder_as_que_nao_vieram(web):  # noqa: F811
    e, _, c, _ = web
    aceitar(c)
    a = c.get("/api/avancado", headers=H).json()
    assert {o["chave"] for o in a["opcoes"]} >= {"protecao.ritmo_adaptativo", "abertura.modo", "limite_matriculas"}
    corpo = {**a, "opcoes": {"protecao.ritmo_adaptativo": False, "abertura.modo": "menu"}}
    assert c.post("/api/avancado", headers=H, json=corpo).status_code == 200
    assert e.settings["protecao"]["ritmo_adaptativo"] is False and e.settings["abertura"]["modo"] == "menu"
    corpo.pop("opcoes")  # página antiga: salvar sem as opções não as apaga
    assert c.post("/api/avancado", headers=H, json=corpo).status_code == 200
    assert e.settings["protecao"]["ritmo_adaptativo"] is False
    r = c.post("/api/avancado", headers=H, json={**corpo, "opcoes": {"abertura.contagem_seg": "999"}})
    assert r.status_code == 400 and r.json()["problemas"]
    n = c.get("/api/notificacoes", headers=H).json()
    r = c.post("/api/notificacoes", headers=H, json={**n, "opcoes": {"notificacoes.vaga_repetir_min": "12"}})
    assert r.status_code == 200 and carregar_settings()["notificacoes"]["vaga_repetir_min"] == 12


# ── Avisos ────────────────────────────────────────────────────────────────

def _gerenciador(**extra):
    from app.core.credentials import CredenciaisNotificacao
    from app.notifications.manager import GerenciadorNotificacoes
    return GerenciadorNotificacoes({}, {}, CredenciaisNotificacao(), **extra)


def test_horario_silencioso_atravessa_a_meia_noite():
    g = _gerenciador(silencio={"ativo": True, "inicio": "23:00", "fim": "07:00"})
    assert g.em_silencio(datetime(2026, 9, 1, 23, 30)) and g.em_silencio(datetime(2026, 9, 1, 3, 0))
    assert not g.em_silencio(datetime(2026, 9, 1, 12, 0))


def test_vaga_que_continua_aberta_nao_repete_o_aviso():
    g = _gerenciador(vaga_repetir_min=5)
    assert g._vaga_repetida("k", {"nova": True}) is False
    assert g._vaga_repetida("k", {"nova": False}) is True
    assert g._vaga_repetida("k", {"nova": True}) is False


# ── Telegram ──────────────────────────────────────────────────────────────

class MotorFalso:
    pausado = False

    def __init__(self):
        self.stop_event, self.chamadas = asyncio.Event(), []

    def snapshot(self):
        return {"alvos": [{"chave": "FGA0211-01", "estado_rotulo": "Sem vagas", "vagas": 0}]}

    def pausar(self):
        self.chamadas.append("pausar")
        return True

    def retomar(self):
        return False

    def parar(self):
        self.chamadas.append("parar")
        self.stop_event.set()


def test_telegram_so_obedece_o_chat_configurado_e_ignora_o_que_e_antigo(monkeypatch):
    from app.notifications import telegram
    respostas, enviados = [], []

    def mensagem(n, chat, texto):
        return {"update_id": n, "message": {"chat": {"id": chat}, "text": texto}}
    lotes = [[mensagem(1, 42, "/parar")],                                   # antiga: descartada
             [mensagem(2, 99, "/parar"), mensagem(3, 42, "/pausar"), mensagem(4, 42, "oi")],
             [mensagem(5, 42, "/parar@meu_bot")]]

    def servidor(req):
        respostas.append(dict(req.url.params))
        return httpx.Response(200, json={"result": lotes.pop(0)})
    original = httpx.AsyncClient
    monkeypatch.setattr(telegram.httpx, "AsyncClient", lambda **k: original(transport=httpx.MockTransport(servidor)))

    async def enviar(_token, chat, texto, *_a, **_k):
        enviados.append((chat, texto))
    monkeypatch.setattr(telegram, "enviar_telegram", enviar)

    async def cenario():
        motor = MotorFalso()
        await asyncio.wait_for(telegram.ComandosTelegram(motor, "token", "42").rodar(), 5)
        return motor
    motor = asyncio.run(cenario())
    assert motor.chamadas == ["pausar", "parar"] and len(enviados) == 2 and {c for c, _t in enviados} == {"42"}
    assert [r["offset"] for r in respostas] == ["-1", "2", "5"]


# ── Terminal ──────────────────────────────────────────────────────────────

@pytest.fixture
def teclas(monkeypatch, capsys):
    """Finge um terminal de verdade e entrega as teclas pedidas, uma a uma."""
    fila = []
    monkeypatch.setattr(teclado, "interativo", lambda: True)
    monkeypatch.setattr(menu, "interativo", lambda: True)
    monkeypatch.setattr(teclado.LeitorTeclas, "esperar", lambda self, segundos=None: fila.pop(0) if fila else None)
    monkeypatch.setattr(menu, "limpar_tela", lambda: None)
    teclado._ultima_escolha.clear()
    return fila


def _menu(*itens, titulo="Teste"):
    teclado.novo_menu(titulo)
    for i in itens:
        teclado.opcao(i)
    return teclado.ler_escolha()


def test_menu_por_setas_numero_e_esc(teclas):
    itens = ("[1] Um", "[2] Dois", "[10] Dez", "[7] Voltar")
    teclas += ["baixo", "enter"]
    assert _menu(*itens) == "2"
    teclas += ["enter"]  # volta onde estava
    assert _menu(*itens) == "2"
    teclas += ["cima", "cima", "enter"]  # dá a volta na lista
    assert _menu(*itens) == "7"
    teclas += ["7"]
    assert _menu(*itens) == "7"
    teclas += ["1", "0"]  # "1" espera: também existe a opção 10
    assert _menu(*itens) == "10"
    teclas += ["1", "enter"]
    assert _menu(*itens) == "1"
    teclas += ["esc"]
    assert _menu(*itens) == "7"
    teclas += ["esc", "enter"]  # no menu principal, ESC só aponta para Sair
    assert _menu("[1] Abrir", "[6] Sair", titulo="") == "6"


def test_menu_de_opcoes_do_terminal_grava(teclas):
    teclas += ["1", "v"]
    antes = carregar_settings()["protecao"]
    menu.menu_opcoes("protecao", titulo="Proteção")  # a 1ª opção é o ritmo automático (liga/desliga)
    depois = carregar_settings()["protecao"]
    assert depois == {**antes, "ritmo_adaptativo": not antes["ritmo_adaptativo"]}


@pytest.mark.parametrize("tecla,modo,abre", [(None, "web", "web"), ("enter", "gui", "gui"), ("m", "web", None), (None, "menu", None)])
def test_abertura_automatica(teclas, monkeypatch, tecla, modo, abre):
    import app.gui.app as gui_app
    import app.web.server as servidor
    s = carregar_settings()
    s["abertura"] = {"modo": modo, "contagem_seg": 3}
    salvar_settings(s)
    abertas = []
    monkeypatch.setattr(servidor, "executar_interface_web", lambda *a, **k: abertas.append("web"))
    monkeypatch.setattr(gui_app, "main", lambda: abertas.append("gui"))
    if tecla:
        teclas.append(tecla)
    assert menu.abrir_conforme_preferencia() is bool(abre)
    assert abertas == ([abre] if abre else [])


def test_sem_terminal_de_verdade_vai_direto_ao_menu(monkeypatch):
    monkeypatch.setattr(menu, "interativo", lambda: False)
    assert menu.abrir_conforme_preferencia() is False


# ── Painel ────────────────────────────────────────────────────────────────

def test_painel_nao_conta_aviso_normal_como_erro_nem_repete_a_mesma_vaga():
    import json
    c = ColetorMetricas()

    def linha(**d):
        c.processar_linha(json.dumps({"timestamp": "2026-09-24 10:00:00", "level": "WARNING", "worker": "W1", "message": "", **d}), ao_vivo=True)
    linha(worker="MAIN", message="⚠️  ATENÇÃO: MODO DRY_RUN ATIVADO.")
    linha(level="CRITICAL", evento="tentativa_iniciada", message="ASSUMINDO O TIRO PARA FGA0211-01!")
    for w in ("W1", "W2", "W3"):
        linha(worker=w, evento="vaga_detectada", codigo="FGA0211", turma="01", vagas=1, latencia_ms=100)
    m = c.snapshot(execucao_ativa=True)
    assert m["erros_totais"] == 0 and m["log_erros"] == []
    assert len(m["registro_vagas"]) == 1 and "3x" in m["registro_vagas"][0] and m["vagas_encontradas"] == 3


# ── Grade de aulas no calendário ──────────────────────────────────────────

def test_grade_vira_eventos_semanais_no_calendario(web):  # noqa: F811
    from app.core.calendario import exportar_grade_ics
    ics = exportar_grade_ics([{"codigo": "FGA0211", "turma": "01", "nome": "Redes; parte 1", "horario": "24M34", "local": "S9"}], "2026.2")
    assert ics.count("BEGIN:VEVENT") == 2 and "\r\nSUMMARY:Redes\\; parte 1\r\n" in ics
    assert "DTSTART:20260810T100000" in ics and "DTSTART:20260812T100000" in ics  # segunda e quarta da 1ª semana
    assert ics.count("RRULE:FREQ=WEEKLY;UNTIL=20261214T235959") == 2
    with pytest.raises(ValueError):
        exportar_grade_ics([{"codigo": "X", "turma": "1", "horario": ""}], "2026.2")
    _e, _, c, _ = web
    assert c.get("/api/minha-matricula/grade.ics", headers=H).status_code == 403  # aviso legal antes
    aceitar(c)
    assert c.get("/api/minha-matricula/grade.ics", headers=H).status_code == 400  # nada sincronizado
    c.post("/api/minha-matricula/sincronizar", headers=H, json={"demo": True})
    r = c.get("/api/minha-matricula/grade.ics", headers=H)
    assert r.status_code == 200 and "BEGIN:VEVENT" in r.text and "grade_de_aulas.ics" in r.headers["content-disposition"]


def test_comparar_benchmark_na_janela_e_no_terminal(monkeypatch, capsys):
    from app.core import benchmarks
    from app.terminal import menu
    res = benchmarks.executar_benchmark(perfil="rapido")
    linhas = benchmarks.texto_comparacao(benchmarks.comparar_benchmarks("baseline-v6.2.0", res["id"]))
    assert len(linhas) == 5 and all("v6.2.0" in linha and "None" not in linha for linha in linhas)
    escolhas = iter(["3", "0"])
    monkeypatch.setattr(menu, "ler_escolha", lambda *a: next(escolhas))
    monkeypatch.setattr(menu, "pausar", lambda: None)
    from app.core.resource_monitor import obter_monitor_recursos
    menu._sub_desempenho_terminal(benchmarks, obter_monitor_recursos, lambda: "")
    assert linhas[0] in capsys.readouterr().out


def test_erro_inesperado_nao_fecha_o_terminal(monkeypatch, capsys):
    from app.terminal import menu
    monkeypatch.setattr(menu, "pausar", lambda: None)
    menu._sem_derrubar(lambda: 1 / 0)
    assert "O programa continua aberto" in capsys.readouterr().out


# ── 8.1: as mesmas opções e funções nos três modos ────────────────────────

def _no_menu(monkeypatch, escolhas, textos=()):
    escolhas, textos = iter(escolhas), iter(textos)
    monkeypatch.setattr(menu, "ler_escolha", lambda *a: next(escolhas))
    monkeypatch.setattr(menu, "pausar", lambda: None)
    monkeypatch.setattr("builtins.input", lambda *a: next(textos))


def _semear_historico():
    from app.core import historico
    from tests.test_historico import _resumo
    dia = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)
    for eid, erros in (("a", 12), ("b", 0)):
        serie = [[dia.timestamp() + i * 60, i % 2] for i in range(14)] if eid == "a" else []
        historico.registrar_execucao(_resumo(eid, dia, vagas=7, erros=erros), {"vagas_series": {"FGA0211-01": serie}})
    return historico


def test_enderecos_do_sigaa_pelo_terminal(monkeypatch, capsys):
    oficial = PADROES_SETTINGS["urls"]["cas_login"]
    _no_menu(monkeypatch, ["1", "1", "v"], ["http://sem-tls.unb.br", "https://novo.unb.br/login", "s"])
    menu.menu_enderecos()
    assert "precisa começar com https" in capsys.readouterr().out
    assert carregar_settings()["urls"]["cas_login"] == "https://novo.unb.br/login"
    _no_menu(monkeypatch, ["p", "v"], ["s"])
    menu.menu_enderecos()
    assert carregar_settings()["urls"]["cas_login"] == oficial


def test_voltar_versao_anterior_pelo_terminal(monkeypatch):
    for workers in (4, 9):
        salvar_settings({**carregar_settings(), "num_workers": workers})
    _no_menu(monkeypatch, ["1"], ["s"])
    menu.menu_versoes_config()
    assert carregar_settings()["num_workers"] == 4


def test_plano_completo_pelo_terminal(monkeypatch):
    from app.core import planejador
    planejador.salvar_plano({"nome": "P", "itens": [{"codigo": "CIC0090"}]})
    _no_menu(monkeypatch, ["1", "a", "r", "v"], ["01,02", "a", "s", "MAT0025", "", "", "", "2"])
    menu._itens_do_plano(planejador, planejador.carregar_planos()[0])
    (item,) = planejador.carregar_planos()[0]["itens"]
    assert (item["codigo"], item["turmas_principais"], item["turmas_alternativas"]) == ("CIC0090", ["01"], ["02"])
    assert item["prioridade"] == "alta" and item["obrigatoria"] is True
    _no_menu(monkeypatch, ["1", "2", "6", "v"], ["20", "Fulano, Beltrano"])
    menu._preferencias_do_plano(planejador, planejador.carregar_planos()[0])
    prefs = planejador.carregar_planos()[0]["preferencias"]
    assert prefs["carga_max_creditos"] == 20 and prefs["minimizar_dias"] is False
    assert prefs["professores_evitados"] == ["Fulano", "Beltrano"]


def test_historico_completo_pelo_terminal(monkeypatch, capsys, tmp_path):
    historico = _semear_historico()
    _no_menu(monkeypatch, ["c", "h", "l", "f", "x", "v"], ["1 2", "1", "FGA0211-01", "30", "s"])
    menu.menu_historico()
    texto = capsys.readouterr().out
    assert "Buscas por segundo" in texto and "1,0%" in texto
    assert carregar_settings()["janela"]["ativa"] is True and "Exportado para" in texto
    assert historico.listar_execucoes() == []


def test_versao_nova_avisa_em_segundo_plano(monkeypatch):
    import threading
    from app.core import distribuicao
    monkeypatch.setattr(distribuicao, "verificar_atualizacao", lambda: {"nova": True, "ultima": "9.0.0", "url": "https://github.com/x"})
    recebidos = []
    distribuicao.verificar_ao_abrir({"atualizacoes": {"verificar_ao_abrir": False}}, recebidos.append)
    assert not [t for t in threading.enumerate() if t.name == "VerificaVersao"] and recebidos == []
    distribuicao.verificar_ao_abrir({"atualizacoes": {"verificar_ao_abrir": True}}, recebidos.append)
    for t in threading.enumerate():
        if t.name == "VerificaVersao":
            t.join(5)
    assert [r["ultima"] for r in recebidos] == ["9.0.0"]


def test_api_recusa_tipos_errados_sem_erro_interno(web):  # noqa: F811
    _, _, c, _ = web
    assert c.post("/api/aviso-legal/aceitar", headers=H, json={"confirmacoes": 1}).status_code == 400
    aceitar(c)
    assert c.get("/api/logs?desde=abc", headers=H).status_code == 200
    assert c.get("/api/catalogo?limite=x&offset=\u00b2", headers=H).status_code == 200
    for rota, corpo in (("catalogo/adicionar", {"turmas": [1, "a"]}), ("minha-matricula/cumpridas", {"cumpridas": 1.5}),
                        ("calendario/confirmar", {"periodo": "2026.2", "janelas": ["x"]}), ("configuracao-inicial/validar", {"pendentes": True, "dados": 1}),
                        ("notificacoes", {"eventos": 3})):
        assert c.post(f"/api/{rota}", headers=H, json=corpo).status_code < 500, rota


# ── Configuração inicial e gráficos nos três modos ──────────────────────

def _com_canais_ativos():
    """Configuração de quem já usa o programa: webhook, e-mail e carga própria."""
    from app.core.credentials import obter_sessao
    s = carregar_settings()
    s.update(num_workers=6, intervalo_busca=1.1, assistente_concluido=True, dry_run=False, modo="matricula")
    s["notificacoes"].update(webhook_ativo=True, email_ativo=True, windows_ativo=True, email={
        "servidor": "smtp.exemplo.com", "porta": 587, "usuario": "a@exemplo.com", "destinatario": "b@exemplo.com", "remetente": "", "seguranca": "starttls"})
    salvar_settings(s)
    n = obter_sessao().notificacao
    n.webhook_url, n.email_senha = "https://exemplo.com/gancho", "senha-de-app"
    return s


def _igual_ao_de_antes(antes):
    depois = carregar_settings()
    for chave in ("num_workers", "intervalo_busca", "dry_run", "modo", "verificacao_previa", "abrir_dashboard_ao_iniciar"):
        assert depois[chave] == antes[chave], chave
    assert depois["notificacoes"] == antes["notificacoes"]


def test_refazer_o_assistente_sem_mudar_nada_mantem_tudo_na_web(web):  # noqa: F811
    e, _, c, _ = web
    aceitar(c)
    antes = _com_canais_ativos()
    e.settings = carregar_settings()
    e.sessao.notificacao.webhook_url, e.sessao.notificacao.email_senha = "https://exemplo.com/gancho", "senha-de-app"
    r = c.get("/api/configuracao-inicial", headers=H)
    assert "senha-de-app" not in r.text and r.json()["tem_email_senha"] is True and "atual" in r.json()["perfis"]
    dados = r.json()["dados"]
    assert c.post("/api/configuracao-inicial/validar", headers=H, json={"etapa": "notificacoes", "dados": dados["notificacoes"]}).json()["ok"]
    assert "manter como está" in " ".join(c.post("/api/configuracao-inicial/resumo", headers=H, json=dados).json()["linhas"])
    assert c.post("/api/assistente/finalizar", headers=H, json=dados).status_code == 200
    _igual_ao_de_antes(antes)
    assert e.sessao.notificacao.email_senha == "senha-de-app"


def test_refazer_o_assistente_sem_mudar_nada_mantem_tudo_no_terminal(raiz_temporaria, monkeypatch):
    from app.terminal import assistente_inicial as ai
    antes = _com_canais_ativos()
    monkeypatch.setattr(ai, "ler_escolha", lambda *a, **k: "p")
    monkeypatch.setattr("builtins.input", lambda *a: "")
    ai.configuracao_inicial()
    _igual_ao_de_antes(antes)


def test_configuracao_inicial_completa_pelo_terminal(raiz_temporaria, monkeypatch, capsys):
    from app.core.config import carregar_disciplinas
    from app.core.credentials import encerrar_sessao, obter_sessao
    from app.terminal import assistente_inicial as ai
    encerrar_sessao()
    escolhas = iter(["p", "1", "3", "p",            # matrícula e CPF errado: não avança
                     "3", "2", "4", "p",            # corrige o CPF e completa
                     "1", "1", "3", "p",            # duas disciplinas e tira a segunda
                     "1", "2", "2", "p",            # matrícula; desliga e religa o DRY RUN
                     "1", "p", "1", "v", "p", "p", "p"])
    textos = iter(["200012345", "123", "", "12345678909", "01/02/2003",
                   "fga0211", "01", "673", "", "", "fga0211", "02", "673", "", ""] + [""] * 10)
    monkeypatch.setattr(ai, "ler_escolha", lambda *a, **k: next(escolhas))
    monkeypatch.setattr("builtins.input", lambda *a: next(textos))
    monkeypatch.setattr(ai.getpass, "getpass", lambda *a: "segredo")
    ai.configuracao_inicial()
    s, saida = carregar_settings(), capsys.readouterr().out
    assert s["assistente_concluido"] and s["modo"] == "matricula" and s["dry_run"] is True and s["num_workers"] == 4
    assert s["notificacoes"]["windows_ativo"] is True and s["carregar_ultima_execucao"] is True
    assert [d.chave() for d in carregar_disciplinas()] == ["FGA0211-01"] and obter_sessao().sigaa.cpf == "123.456.789-09"
    assert "11 dígitos" in saida and "segredo" not in saida
    encerrar_sessao()


def test_graficos_do_historico_em_texto(raiz_temporaria, monkeypatch, capsys):
    from app.core import historico
    assert historico.texto_graficos() == "Nenhuma execução no período."
    _semear_historico()
    _no_menu(monkeypatch, ["g", "v"], [""] * 5)
    menu.menu_historico()
    saida = capsys.readouterr().out
    assert "Vagas vistas e horas monitoradas por dia" in saida and "█" in saida and "Quando as vagas abriram" in saida


def test_resumo_periodico_diz_o_que_mudou():
    from app.core.alertas import texto_resumo_periodico, totais_resumo
    snap = {"telemetria": {"requisicoes": 100, "vagas_vistas": 1, "erros": {}}, "alvos": [
        {"chave": "FGA0211-01", "ativo": True, "vagas": 3}, {"chave": "MAT0025-02", "ativo": True, "vagas": 0}]}
    antes = totais_resumo(snap)
    assert "Desde o último" not in texto_resumo_periodico(snap)
    snap["telemetria"] = {"requisicoes": 250, "vagas_vistas": 4, "erros": {"timeout": {"total": 2}}}
    texto = texto_resumo_periodico(snap, anterior=antes)
    assert "Desde o último resumo: 150 buscas, 3 vaga(s) vista(s), 2 erro(s)." in texto
    assert "Com vaga na última leitura: FGA0211-01 (3)." in texto and "MAT0025" not in texto
