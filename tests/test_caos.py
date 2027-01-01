"""SIGAA simulado falhando ao acaso: queda de rede, HTTP 5xx, páginas vazias, cortadas ou ilegíveis e
confirmações sem resposta. Não importa o que o programa faz em cada caso; importa o que NUNCA pode acontecer."""
from __future__ import annotations

import asyncio
import logging
import random

import httpx
import pytest

from app.core import engine
from app.core.sigaa_session import autenticar
from tests import test_engine_fluxo as fluxo
from tests.test_engine_fluxo import credenciais, sigaa  # noqa: F401

ERROS_REDE = [httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError, httpx.PoolTimeout]


class SigaaCaotico(fluxo.SigaaSimulado):
    def __init__(self, semente: int, chance: float):
        super().__init__(vagas=2)
        self.sorte, self.chance = random.Random(semente), chance
        self.matriculadas, self.confirmacoes, self.turma = [], [], None

    def __call__(self, req: httpx.Request) -> httpx.Response:
        sorte = self.sorte
        if req.url.path == fluxo.ACTION_CONFIRMACAO:
            return self._confirmar(req)
        if b"idTurma=" in req.content:
            self.turma = "01" if b"idTurma=999" in req.content else "02"
        if sorte.random() >= self.chance:
            return super().__call__(req)
        caso = sorte.randrange(6)
        if caso < 2:
            raise sorte.choice(ERROS_REDE)("simulado", request=req)
        if caso == 2:
            return httpx.Response(sorte.choice([403, 404, 500, 502, 503]), text="<html>erro</html>")
        if caso == 3:
            return httpx.Response(429, headers={"Retry-After": sorte.choice(["0", "abc", "-5"])}, text="calma")
        if caso == 4:
            return httpx.Response(200, content=sorte.randbytes(sorte.choice([0, 300])))
        texto = super().__call__(req).text
        return httpx.Response(200, text=texto[:sorte.randrange(len(texto))])

    def _confirmar(self, req):
        sorte = self.sorte
        self.confirmacoes.append(self.turma)
        if sorte.random() < self.chance / 2:
            raise httpx.ConnectError("não saiu", request=req)
        if self.turma in self.matriculadas:
            return httpx.Response(200, text="<html><ul class='erros'><li>Você já está matriculado</li></ul></html>")
        self.matriculadas.append(self.turma)
        self.menu_portal = fluxo.TURMA_NO_PORTAL + "</html>"
        if sorte.random() < 0.6:  # valeu, mas a resposta se perde de algum jeito
            if sorte.random() < 0.5:
                raise httpx.ReadTimeout("sem resposta", request=req)
            return httpx.Response(sorte.choice([200, 500, 502]), text="")
        return httpx.Response(200, text="<html><div class='info'>Matrícula realizada com sucesso!</div></html>")


@pytest.mark.parametrize("modo,dry_run", [("matricula", False), ("matricula", True), ("monitoramento", False)])
@pytest.mark.parametrize("semente", range(6))
def test_invariantes_sob_falhas_aleatorias(monkeypatch, semente, modo, dry_run):
    simulado, original, dormir = SigaaCaotico(semente, 0.2), httpx.AsyncClient, asyncio.sleep
    monkeypatch.setattr(engine.httpx, "AsyncClient", lambda *a, **k: original(*a, **{**k, "transport": httpx.MockTransport(simulado)}))
    monkeypatch.setattr(engine.asyncio, "sleep", lambda s, *a: dormir(min(s, 0.004), *a))
    monkeypatch.setattr(engine.SigaaWorker, "ESPERAS_CONFERENCIA_SEG", (0.0,))
    monkeypatch.setattr(engine.SigaaWorker, "ESPERA_FALHA_BASE_SEG", 0.01)
    motor = engine.MotorMatricula(
        credenciais=credenciais(), disciplinas=[["FGA0211", "01", 673, "calculo"], ["FGA0211", "02", 673, "calculo"]], num_workers=2,
        intervalo_busca=0.01, timeout_req=2, dry_run=dry_run, modo=modo, logger=logging.getLogger("teste_caos"))

    async def cenario():
        tarefa = asyncio.create_task(motor.executar())
        await asyncio.wait([tarefa], timeout=2)
        motor.parar()
        await asyncio.wait_for(tarefa, 8)
    asyncio.run(cenario())
    estados = {c: a["estado"] for c, a in motor.estado_alvos.items()}
    if modo == "monitoramento":
        assert not simulado.posts_selecao()
    if modo == "monitoramento" or dry_run:
        assert not simulado.confirmacoes
        return
    assert len(set(simulado.matriculadas)) <= 1, "nunca as duas alternativas do mesmo grupo"
    for turma in ("01", "02"):
        assert estados[f"FGA0211-{turma}"] != "matriculada" or turma in simulado.matriculadas, "nunca anunciar o que não aconteceu"


def _motor_do_grupo(**opcoes):
    return engine.MotorMatricula(credenciais=credenciais(), disciplinas=[["FGA0211", "01", 673, "g"], ["MAT0025", "02", 518, "g"]],
                                 num_workers=1, dry_run=False, logger=logging.getLogger("teste_caos"), **opcoes)


def test_confirmacao_sem_resposta_segura_as_alternativas_ate_o_portal_responder():
    """Regressão: a alternativa era confirmada enquanto a primeira ainda podia ter valido."""
    motor = _motor_do_grupo()
    worker = engine.SigaaWorker(0, motor)
    motor.aplicar_resultado(worker, "FGA0211-01", "FGA0211", "01", "INCERTO")
    assert not motor.reservar_confirmacao("MAT0025-02")
    motor.atualizar_alvo("FGA0211-01", "departamento_indisponivel")
    assert motor.estado_alvos["FGA0211-01"]["estado"] == "incerta", "a pessoa precisa continuar vendo o aviso"
    depois = motor.estado_alvos["FGA0211-01"]["pendente_desde"] + 1
    motor.conferir_pendentes(worker, "<html>página cortada", depois)
    motor.conferir_pendentes(worker, "<html></html>", depois - 2)  # página pedida antes da confirmação não serve
    assert not motor.reservar_confirmacao("MAT0025-02")
    motor.conferir_pendentes(worker, "<html></html>", depois)
    assert motor.reservar_confirmacao("MAT0025-02")


def test_portal_mostra_que_a_confirmacao_valeu_e_dispensa_o_grupo():
    motor = _motor_do_grupo()
    worker = engine.SigaaWorker(0, motor)
    motor.aplicar_resultado(worker, "FGA0211-01", "FGA0211", "01", "INCERTO")
    motor.conferir_pendentes(worker, f"<html>{fluxo.TURMA_NO_PORTAL}</html>", motor.estado_alvos["FGA0211-01"]["pendente_desde"] + 1)
    assert motor.estado_alvos["FGA0211-01"]["estado"] == "matriculada"
    assert motor.estado_alvos["MAT0025-02"]["estado"] == "dispensada" and not motor.alvos_ativos


def test_pagina_quebrada_no_login_nao_e_senha_recusada():
    """Regressão: uma página vazia no login encerrava a execução como "senha recusada"."""
    urls = engine.URLS_PADRAO

    def entrar(cas, portal):
        senhas = []

        def responder(req):
            if req.method == "POST":
                senhas.append(req.content)
            return httpx.Response(200, text=cas if "autenticacao" in req.url.host else portal)

        async def cenario():
            async with httpx.AsyncClient(transport=httpx.MockTransport(responder)) as cliente:
                return (await autenticar(cliente, urls, credenciais())).motivo
        return asyncio.run(cenario()), len(senhas)
    assert entrar(fluxo.PAGINA_CAS, "") == ("inesperado", 1)
    assert entrar("", "") == ("inesperado", 0), "sem formulário a senha não é enviada"
    assert entrar("", fluxo.PAGINA_PORTAL) == ("ok", 0), "sessão ainda válida"
    assert entrar(fluxo.PAGINA_CAS, "<html>Usuário e/ou senha inválidos</html>") == ("recusado", 1)


def test_login_irreconhecivel_para_so_sem_nenhum_login_aceito():
    motor = _motor_do_grupo()
    motor.registrar_login("ok")
    for _ in range(20):
        motor.registrar_login("inesperado")
    assert motor.motivo_forcado is None
    motor = _motor_do_grupo()
    for _ in range(6):
        motor.registrar_login("inesperado")
    assert motor.motivo_forcado == "login_inesperado"
