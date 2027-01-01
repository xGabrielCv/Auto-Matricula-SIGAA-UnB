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
