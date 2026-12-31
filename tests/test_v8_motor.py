"""Motor na 8.0: confirmação sem resposta, login único, avisos do portal, consulta agrupada,
ritmo adaptativo, limite de matrículas e avisos de vaga. Tudo contra o SIGAA simulado."""
from __future__ import annotations

import logging

import httpx
import pytest

from app.core import engine
from app.core.protecao import RitmoAdaptativo
from app.core.regras import interpretar_confirmacao
from app.core.sigaa_session import ACAO_MATRICULA_EXTRA_PADRAO, acao_menu_matricula_extra
from tests.test_engine_fluxo import credenciais, montar, rodar, rodar_ate, sigaa  # noqa: F401


def motor_com(disciplinas, **opcoes):
    eventos = []
    motor = engine.MotorMatricula(
        credenciais=credenciais(), disciplinas=disciplinas, intervalo_busca=0.01, timeout_req=5,
        logger=logging.getLogger("teste_v8"), on_evento=lambda t, d: eventos.append((t, d)),
        **{"num_workers": 1, "dry_run": True, "modo": "matricula", **opcoes})
    return motor, eventos


@pytest.fixture(autouse=True)
def sem_espera(monkeypatch):
    monkeypatch.setattr(engine.SigaaWorker, "ESPERAS_CONFERENCIA_SEG", (0.0, 0.0))


# ── Confirmação que sai e não volta ──────────────────────────────────────

@pytest.mark.parametrize("erro", [httpx.ReadTimeout, httpx.RemoteProtocolError, 502])
def test_confirmacao_sem_resposta_e_conferida_no_portal(sigaa, erro):  # noqa: F811
    sigaa.erro_confirmacao, sigaa.confirma_mesmo_sem_responder = erro, True
    motor, eventos = montar(dry_run=False)
    rodar(motor)
    assert len(sigaa.posts_confirmacao()) == 1, "nunca reenviar uma confirmação que pode ter valido"
    assert motor.estado_alvos["FGA0211-01"]["estado"] == "matriculada"
    assert "matricula_sucesso" in [t for t, _d in eventos]


def test_confirmacao_incerta_avisa_e_depois_reconhece_que_valeu(sigaa):  # noqa: F811
    sigaa.erro_confirmacao = httpx.ReadTimeout
    motor, eventos = montar(dry_run=False)

    original = motor.aplicar_resultado

    def aplicar(*args, **kwargs):  # depois da primeira tentativa o SIGAA volta e diz que já é sua
        original(*args, **kwargs)
        sigaa.erro_confirmacao, sigaa.resposta_final = None, "<ul class='erros'><li>Você já está matriculado</li></ul>"

    motor.aplicar_resultado = aplicar
    rodar(motor)
    tipos = [t for t, _d in eventos]
    assert "matricula_incerta" in tipos and "matricula_sucesso" in tipos and "matricula_bloqueada" not in tipos
    assert motor.estado_alvos["FGA0211-01"]["estado"] == "matriculada"


def test_falha_antes_de_enviar_volta_a_tentar(sigaa):  # noqa: F811
    sigaa.erro_confirmacao = httpx.ConnectError
    motor, eventos = montar(dry_run=False)
    rodar_ate(motor, lambda m: len(sigaa.posts_confirmacao()) >= 2)
    assert "matricula_falha" in [t for t, _d in eventos] and "matricula_incerta" not in [t for t, _d in eventos]


@pytest.mark.parametrize("html,resultado,categoria", [
    ("<div class='info'>Matrícula realizada com sucesso!</div>", "SUCESSO", "sucesso"),
    ("<p>Suporte ao sucesso acadêmico</p><ul class='erros'><li>Não há vagas</li></ul>", "FALHA", "vaga_esgotada"),
    ("<p>sucesso</p><div class='erro'>Choque de horário</div>", "ERRO_REGRA", "choque_horario"),
    ("<div>A operação não foi realizada com sucesso.</div>", "FALHA", "desconhecido"),
    ("<div class='alert'>Atenção</div>Operação realizada", "SUCESSO", "sucesso"),
])
def test_interpretar_confirmacao(html, resultado, categoria):
    r = interpretar_confirmacao(html)
    assert (r["resultado"], r["categoria"]) == (resultado, categoria)


# ── Login ─────────────────────────────────────────────────────────────────

def test_senha_errada_com_varios_workers_faz_um_unico_login(sigaa):  # noqa: F811
    sigaa.login_recusado = True
    motor, _ = motor_com([["FGA0211", "01", 673]], num_workers=8, protecao={"logins_simultaneos": 0})
    rodar(motor)
    posts = [r for r in sigaa.requisicoes if r[0] == "POST" and "sso-server" in r[1]]
    assert len(posts) == 1 and motor.motivo_fim == "login_recusado"


def test_captcha_no_login_para_e_avisa(sigaa):  # noqa: F811
    sigaa.captcha = True
    motor, eventos = motor_com([["FGA0211", "01", 673]], num_workers=3)
    rodar(motor)
    assert motor.motivo_fim == "captcha_login" and eventos[0][0] == "parada_seguranca"


def test_varios_avisos_depois_do_login(sigaa):  # noqa: F811
    sigaa.avisos_login = 3
    motor, eventos = montar()
    rodar(motor)
    avisos = [d for m, c, d in sigaa.requisicoes if c.endswith("telaAvisoLogon.jsf")]
    assert len(avisos) == 3 and "matricula_sucesso" in [t for t, _d in eventos]
    assert all("continuar" in d and "naoMostrar" not in d and "sair" not in d for d in avisos)


def test_acao_do_menu_vem_do_portal(sigaa):  # noqa: F811
    sigaa.menu_portal = "<script>['x', 'menu_novo:B]#{ matriculaExtraordinaria.iniciar }', null]</script>"
    motor, _ = montar()
    rodar(motor)
    enviadas = [d["jscook_action"][0] for m, c, d in sigaa.requisicoes if "jscook_action" in d]
    assert enviadas == ["menu_novo:B]#{ matriculaExtraordinaria.iniciar }"]
    assert acao_menu_matricula_extra("<html></html>") == ACAO_MATRICULA_EXTRA_PADRAO


def test_progresso_so_conta_quem_entrou(sigaa):  # noqa: F811
    motor, _ = motor_com([["FGA0211", "01", 673]], num_workers=2)
    for i, estado in enumerate(("fila_login", "aguardando")):
        w = engine.SigaaWorker(i, motor)
        w.estado = estado
        motor._workers.append(w)
    assert motor._progresso_login() == {"logados": 0, "total": 2}


# ── Consulta agrupada, limite e avisos de vaga ───────────────────────────

def test_uma_busca_atende_todas_as_turmas_da_disciplina(sigaa):  # noqa: F811
    motor, _ = motor_com([["FGA0211", "01", 673], ["FGA0211", "02", 673], ["FGA0211", "09", 673]], modo="monitoramento")
    rodar_ate(motor, lambda m: m.estado_alvos["FGA0211-09"]["buscas"] >= 4)
    buscas = sum("form:buscar" in d for _m, _c, d in sigaa.requisicoes)
    leituras = [a["buscas"] for a in motor.estado_alvos.values()]
    assert max(leituras) <= buscas and motor.estado_alvos["FGA0211-02"]["vagas"] == 5


def test_limite_de_matriculas_encerra_sozinho(sigaa):  # noqa: F811
    motor, _ = motor_com([["FGA0211", "01", 673], ["FGA0211", "02", 673]], limite_matriculas=1)
    rodar(motor)
    assert motor.garantidas == 1 and motor.motivo_fim == "limite_atingido"


def test_confirmacoes_simultaneas_nao_passam_do_limite_nem_do_grupo(sigaa):  # noqa: F811
    motor, _ = motor_com([["FGA0211", "01", 673], ["MAT0025", "02", 518]], limite_matriculas=1)
    assert motor.reservar_confirmacao("FGA0211-01") and not motor.reservar_confirmacao("MAT0025-02")
    motor.confirmando.clear()  # a primeira falhou: a outra pode tentar
    assert motor.reservar_confirmacao("MAT0025-02")
    motor, _ = motor_com([["FGA0211", "01", 673, "calc"], ["FGA0211", "02", 673, "calc"], ["MAT0025", "02", 518]])
    assert motor.reservar_confirmacao("FGA0211-01") and not motor.reservar_confirmacao("FGA0211-02")
    assert motor.reservar_confirmacao("MAT0025-02")


def test_vaga_nova_e_vaga_fechada(sigaa):  # noqa: F811
    motor, eventos = montar(modo="monitoramento")
    assert motor.registrar_leitura_vagas("FGA0211-01", 2) is True
    assert motor.registrar_leitura_vagas("FGA0211-01", 2) is False
    assert motor.registrar_leitura_vagas("FGA0211-01", 3) is True
    assert motor.registrar_leitura_vagas("FGA0211-01", 0) is False
    assert [t for t, _d in eventos] == ["vaga_fechada"] and eventos[0][1]["codigo"] == "FGA0211"


def test_ritmo_cede_com_lentidao_e_volta(monkeypatch):
    relogio = [0.0]
    monkeypatch.setattr("app.core.protecao.time.monotonic", lambda: relogio[0])
    r = RitmoAdaptativo()
    for _ in range(5):
        r.registrar_latencia(200)
    assert r.fator == 1.0
    for _ in range(12):
        relogio[0] += 2
        r.registrar_latencia(3000)
    assert 1.5 < r.fator <= r.FATOR_MAX
    for _ in range(200):
        r.registrar_latencia(200)
    assert r.fator == 1.0
    desligado = RitmoAdaptativo(ativo=False)
    relogio[0] += 5
    desligado.registrar_sobrecarga()
    assert desligado.fator == 1.0
