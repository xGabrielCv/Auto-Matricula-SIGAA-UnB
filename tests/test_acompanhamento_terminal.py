"""Acompanhamento da execução no terminal (sugestões 014/017): parada pela
tecla Q, alternância painel/log com D e modo sem teclado (entrada redirecionada)."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time

import pytest

from app.terminal import acompanhamento


class MotorFalso:
    execucao_id = "teste-terminal"
    modo = "monitoramento"
    dry_run = True

    def __init__(self, dura_seg=None):
        self.log = logging.getLogger("teste_acompanhamento")
        self.dura_seg = dura_seg
        self.parado_por_pedido = False

    async def executar(self):
        inicio = time.time()
        while not self.parado_por_pedido:
            if self.dura_seg is not None and time.time() - inicio > self.dura_seg:
                return
            await asyncio.sleep(0.02)

    def parar(self):
        self.parado_por_pedido = True


class TeclasFalsas:
    """Substitui o leitor de teclado: devolve a sequência programada, uma tecla por leitura."""
    sequencia = []

    def __init__(self):
        self.disponivel = True
        self._fila = list(TeclasFalsas.sequencia)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def ler(self):
        return self._fila.pop(0) if self._fila else None


def test_sem_teclado_espera_o_motor_terminar(raiz_temporaria):
    motor = MotorFalso(dura_seg=0.3)
    saida = []
    assert acompanhamento.acompanhar_execucao(motor, entrada_interativa=False, imprimir=saida.append) is None
    assert not motor.parado_por_pedido
    assert any("Ctrl+C" in s for s in saida)


def test_tecla_q_no_painel_para_com_seguranca(raiz_temporaria, monkeypatch):
    TeclasFalsas.sequencia = [None, None, "q"]
    monkeypatch.setattr(acompanhamento, "LeitorTeclas", TeclasFalsas)
    motor = MotorFalso()
    inicio = time.time()
    acompanhamento.acompanhar_execucao(motor, imprimir=lambda _t: None)
    assert motor.parado_por_pedido and time.time() - inicio < 10


def test_tecla_d_alterna_para_linhas_de_log_e_q_para(raiz_temporaria, monkeypatch):
    TeclasFalsas.sequencia = [None, "d", None, "q"]
    monkeypatch.setattr(acompanhamento, "LeitorTeclas", TeclasFalsas)
    motor = MotorFalso()
    saida = []
    acompanhamento.acompanhar_execucao(motor, imprimir=saida.append)
    assert motor.parado_por_pedido
    assert any("Linhas de log" in s for s in saida) and any("Parando com segurança" in s for s in saida)


def test_console_volta_ao_normal_depois_do_painel(raiz_temporaria, monkeypatch):
    TeclasFalsas.sequencia = ["q"]
    monkeypatch.setattr(acompanhamento, "LeitorTeclas", TeclasFalsas)
    motor = MotorFalso()
    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(logging.INFO)
    motor.log.addHandler(handler)
    try:
        acompanhamento.acompanhar_execucao(motor, imprimir=lambda _t: None)
        assert handler.level == logging.INFO  # o painel silencia o console só enquanto está na tela
    finally:
        motor.log.removeHandler(handler)


def test_eventos_recentes_filtra(raiz_temporaria):
    import json
    pasta = raiz_temporaria / "data"
    pasta.mkdir(exist_ok=True)
    linhas = [
        {"timestamp": "2026-01-01 10:00:01", "level": "WARNING", "worker": "W0", "message": "[W0] ⏳ Timeout (Socket Preso). Ressuscitando worker..."},
        {"timestamp": "2026-01-01 10:00:02", "level": "WARNING", "worker": "W1", "message": "[W1] 🚨 VAGA DETECTADA (80ms) -> FGA0211-01 (1 vaga(s))!"},
        "linha corrompida",
    ]
    (pasta / "sigaa_sniper_audit.json").write_text(
        "".join((json.dumps(l, ensure_ascii=False) if isinstance(l, dict) else l) + "\n" for l in linhas), encoding="utf-8")
    assert len(acompanhamento.eventos_recentes()) == 2
    assert [e.categoria for e in acompanhamento.eventos_recentes(categoria="REDE")] == ["REDE"]
    assert acompanhamento.eventos_recentes(texto="fga0211")[0].worker == "W1"


def test_executor_nao_perde_pedido_de_parada_antes_do_loop_existir():
    """Regressão: ExecutorMotor.parar() chamado antes de a thread criar o event
    loop era ignorado e o motor continuava rodando."""
    from app.core.runner import ExecutorMotor
    motor = MotorFalso()
    executor = ExecutorMotor(motor)
    executor.parar()
    executor.iniciar()
    executor.aguardar(timeout=5)
    assert not executor.em_execucao() and motor.parado_por_pedido


def test_painel_do_terminal_mostra_disciplinas_do_motor(raiz_temporaria, monkeypatch):
    """Com um motor real (SIGAA simulado), o painel inclui a tabela de disciplinas."""
    import httpx
    from rich.console import Console
    from app.core import engine
    from app.dashboard.cli_dashboard import gerar_painel_alvos, montar_layout
    from tests.test_engine_fluxo import SigaaSimulado, montar
    simulado = SigaaSimulado()
    original = httpx.AsyncClient
    monkeypatch.setattr(engine.httpx, "AsyncClient", lambda *a, **k: original(*a, **{**k, "transport": httpx.MockTransport(simulado)}))
    motor, _ = montar(dry_run=True)
    asyncio.run(asyncio.wait_for(motor.executar(), 15))
    console = Console(record=True, width=120, legacy_windows=False)
    console.print(gerar_painel_alvos(motor.snapshot()))
    texto = console.export_text()
    assert "FGA0211-01" in texto and "DRY RUN" in texto and "Execução encerrada" in texto
    assert montar_layout(com_rodape=True, qtd_alvos=1)["alvos"] is not None


def test_fluxo_completo_do_terminal_ate_o_resumo(raiz_temporaria, monkeypatch, capsys):
    """Menu [2] em DRY RUN, de ponta a ponta no mesmo processo: credenciais validadas,
    disciplina, execução real do motor (SIGAA simulado) e resumo impresso no fim."""
    import builtins
    import httpx
    from app.core import engine
    from app.core.config import Disciplina, salvar_disciplinas
    from app.terminal import menu
    from tests.test_engine_fluxo import SigaaSimulado
    simulado = SigaaSimulado()
    original = httpx.AsyncClient
    monkeypatch.setattr(engine.httpx, "AsyncClient", lambda *a, **k: original(*a, **{**k, "transport": httpx.MockTransport(simulado)}))
    monkeypatch.setattr(menu, "limpar_tela", lambda: None)
    salvar_disciplinas([Disciplina("FGA0211", "01", 673)])
    respostas = iter([
        "200012345",          # matrícula
        "123.456.789-00",     # CPF inválido → programa pede de novo
        "01022003",           # nascimento (normalizado)
        "",                   # "Digitar CPF e data de novo?" → sim (padrão)
        "12345678909", "01/02/2003",
        "5",                  # menu de disciplinas: [5] Continuar (1 disciplina cadastrada)
        "",                   # DRY RUN? [S/n] → sim
        "",                   # ENTER para iniciar
        "",                   # pausa final
    ])
    monkeypatch.setattr(builtins, "input", lambda _p="": next(respostas))
    monkeypatch.setattr(menu.getpass, "getpass", lambda _p="": "s3nh@")
    menu.fluxo_execucao("matricula")
    saida = capsys.readouterr().out
    assert "CPF inválido" in saida
    assert "Resumo da execução" in saida and "Matrícula simulada (DRY RUN)" in saida
    assert simulado.posts_confirmacao() == []  # DRY RUN nunca confirma


def test_tecla_p_pausa_e_retoma(raiz_temporaria, monkeypatch):
    class MotorPausavel(MotorFalso):
        pausado = False
        motivo_pausa = None
        historico = []

        def pausar(self, motivo):
            self.pausado = True
            MotorPausavel.historico.append("pausar")

        def retomar(self, motivo):
            self.pausado = False
            MotorPausavel.historico.append("retomar")

    TeclasFalsas.sequencia = [None, "p", None, "p", None, "q"]
    monkeypatch.setattr(acompanhamento, "LeitorTeclas", TeclasFalsas)
    motor = MotorPausavel()
    acompanhamento.acompanhar_execucao(motor, imprimir=lambda _t: None)
    assert MotorPausavel.historico == ["pausar", "retomar"] and motor.parado_por_pedido


@pytest.mark.parametrize("colunas,linhas", [(80, 24), (100, 30), (120, 30), (130, 40)])
def test_painel_do_terminal_cabe_em_qualquer_tamanho(colunas, linhas):
    """Regressão: as duas últimas disciplinas e os números do topo ficavam fora do painel."""
    from rich.console import Console
    from app.dashboard.cli_dashboard import atualizar_layout, montar_layout
    from app.dashboard.metrics import ColetorMetricas
    agora = time.time()

    def alvo(i, estado="buscando"):
        return {"chave": f"FGA{i:04d}-01", "estado": estado, "estado_rotulo": "Buscando", "vagas": 0, "ativo": True, "ultima_leitura": agora, "buscas": 9, "vagas_vistas": 0}
    snap = {"alvos": [alvo(1), alvo(2)], "workers": [], "num_workers": 6, "inicio": agora, "fim": None, "fase": "monitorando",
            "telemetria": {"pontos": [{"t": agora - i, "req": i % 9, "p50": 200 + i, "p95": 300, "erros": {}} for i in range(60)]}}
    layout = montar_layout(com_rodape=True, qtd_alvos=2)
    console = Console(record=True, width=colunas, height=linhas, legacy_windows=False, file=open(os.devnull, "w", encoding="utf-8"))
    atualizar_layout(layout, ColetorMetricas(), acompanhamento._rodape(MotorFalso(), False), snap, console.size)
    console.print(layout)
    texto = console.export_text()
    for esperado in ("FGA0001-01", "FGA0002-01", "Resposta, último minuto: ", "Buscas/s, último minuto: ", "█", "Rodando há", "aguardando", "ver linhas de log"):
        assert esperado in texto, (esperado, texto)
    assert "…" not in texto.replace("disciplinas…", "").replace("execução…", "")


def test_painel_do_terminal_com_muitas_disciplinas_mostra_primeiro_as_com_vaga():
    from rich.console import Console
    from app.dashboard.cli_dashboard import gerar_painel_alvos
    alvos = [{"chave": f"D{i}", "estado": "vaga" if i == 11 else "buscando", "estado_rotulo": "x", "vagas": 1, "ativo": True, "ultima_leitura": None,
              "buscas": 0, "vagas_vistas": 0} for i in range(12)]
    console = Console(record=True, width=120, legacy_windows=False, file=open(os.devnull, "w", encoding="utf-8"))
    console.print(gerar_painel_alvos({"alvos": alvos, "workers": [], "num_workers": 6, "inicio": 1, "fim": None, "fase": "monitorando"}))
    texto = console.export_text()
    assert "D11" in texto and "e mais 4 disciplina(s)" in texto


def test_texto_com_colchetes_nao_quebra_o_terminal(capsys):
    """Regressão: "[/algo]" numa mensagem de erro era lido como formatação e derrubava a tela."""
    from types import SimpleNamespace
    from rich.console import Console
    from app.dashboard.cli_dashboard import gerar_painel_erros
    from app.dashboard.metrics import ColetorMetricas
    coletor = ColetorMetricas()
    coletor.stats["log_erros"].appendleft("W1: falha em [/sigaa/x] e [VERIFICACAO]")
    console = Console(record=True, width=100, legacy_windows=False, file=open(os.devnull, "w", encoding="utf-8"))
    console.print(gerar_painel_erros(coletor))
    assert "[/sigaa/x] e [VERIFICACAO]" in console.export_text()
    acompanhamento.imprimir_eventos([SimpleNamespace(categoria="REDE", timestamp="22:00:00", worker="W1", titulo="[b]", corpo="[/x] fora")])
    assert "[/x] fora" in capsys.readouterr().out


def test_falha_ao_desenhar_o_painel_nao_abandona_a_execucao(raiz_temporaria, monkeypatch):
    """Regressão: o erro voltava ao menu com o motor ainda rodando, sem nenhum controle na tela."""
    from app.dashboard import cli_dashboard

    def quebrar(*_a, **_k):
        raise ValueError("desenho")
    monkeypatch.setattr(cli_dashboard, "atualizar_layout", quebrar)
    monkeypatch.setattr(acompanhamento, "LeitorTeclas", TeclasFalsas)
    TeclasFalsas.sequencia = [None, None, "q"]
    motor, mensagens = MotorFalso(), []
    assert acompanhamento.acompanhar_execucao(motor, entrada_interativa=True, imprimir=mensagens.append) is None
    assert motor.parado_por_pedido and any("A execução continua" in m for m in mensagens)


def test_linha_do_tempo_no_terminal(raiz_temporaria, monkeypatch, capsys):
    from app.terminal import menu
    pasta = raiz_temporaria / "data"
    pasta.mkdir(exist_ok=True)
    base = {"level": "INFO", "worker": "MAIN", "execucao_id": "exec-1"}
    linhas = [{**base, "timestamp": "2026-12-31 10:00:00.000", "evento": "sessao_iniciada", "message": "SESSAO_INICIADA id=exec-1"},
              {**base, "timestamp": "2026-12-31 11:59:00.000", "level": "ERROR", "worker": "W1", "evento": "falha_rede", "message": "Falha de rede [/x]"},
              {**base, "timestamp": "2026-12-31 11:59:10.000", "level": "ERROR", "worker": "W2", "evento": "falha_rede", "message": "Falha de rede [/x]"}]
    (pasta / "sigaa_sniper_audit.json").write_text("".join(json.dumps(x) + "\n" for x in linhas), encoding="utf-8")
    respostas = iter(["3", "2", "2", "7", "1", "", "5"])  # última hora; só erros; mantém a execução; voltar
    monkeypatch.setattr("builtins.input", lambda *_a: next(respostas))
    monkeypatch.setattr(menu, "limpar_tela", lambda: None)
    menu.menu_linha_do_tempo()
    saida = capsys.readouterr().out
    assert "2 de 2 evento(s)" in saida and "1 de 1 evento(s)" in saida and "×2" in saida
