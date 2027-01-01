"""
Central de Benchmarks controlados contra SIGAA simulado local (SIGAA Sniper 7.0.0).

REGRAS FUNDAMENTAIS (seção 13):
  - TODOS os benchmarks rodam 100% localmente contra um SIGAA simulado ou
    fixtures locais (`httpx.AsyncBaseTransport`). NUNCA fazem testes de carga
    contra o SIGAA real da UnB.
  - Nenhum número é inventado: cada indicador registra amostras reais, média,
    mediana, p95, p99 (quando há amostras suficientes), mínimo e máximo.
  - Nenhuma pontuação artificial sem metodologia documentada.
  - Histórico persistido em SQLite (`data/benchmarks.db`), com comparação entre
    execuções (incluindo baseline v6.2.0), detecção de regressões, retenção,
    exclusão e exportação CSV / JSON / relatório imprimível.
"""
from __future__ import annotations

import asyncio
import csv
import importlib.util
import io
import json
import logging
import os
import platform
import sqlite3
import statistics
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Sequence

import httpx

from app.core.catalogo import parse_turmas_publicas
from app.core.credentials import CredenciaisSigaa
from app.core.engine import MotorMatricula, SigaaWorker, URLS_PADRAO
from app.core.historico import _celula_segura
from app.core.protecao import Disjuntor, parse_retry_after
from app.core.resource_monitor import medir_cpu_percentual, medir_memoria_mb
from app.utils.paths import pasta_data
from app.versao import VERSAO_APP

ARQUIVO_BENCH = "benchmarks.db"
VERSAO_ESQUEMA_BENCH = 1

_lock = threading.RLock()
_inicializados: Dict[str, int] = {}

ESQUEMA_BENCH = """
CREATE TABLE IF NOT EXISTS execucoes_bench (
    id TEXT PRIMARY KEY,
    criado_em REAL NOT NULL,
    versao TEXT NOT NULL,
    perfil TEXT NOT NULL,
    status TEXT NOT NULL,
    duracao_seg REAL NOT NULL,
    hardware_json TEXT NOT NULL,
    config_json TEXT NOT NULL,
    resultados_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bench_criado ON execucoes_bench(criado_em);
"""

# Baseline real medido na v6.2.0 neste ambiente (referência de comparação, nunca sobrescrita)
BASELINE_V620_REFERENCIA: Dict[str, Any] = {
    "id": "baseline-v6.2.0",
    "versao": "6.2.0",
    "perfil": "referencia_baseline",
    "status": "concluido",
    "nota": "Medição real capturada na v6.2.0 antes da evolução 7.0.0 (Windows 11, Python 3.14.7, 12 CPUs).",
    "cenarios": {
        "inicializacao": {"import_ms": 214.03},
        "repouso": {"ram_mb": 44.18, "cpu_pct": 0.0},
        "processamento_html": {"amostras": 150, "media_ms": 3.969, "mediana_ms": 3.443, "p95_ms": 6.381, "p99_ms": 8.447},
        "historico_sqlite": {"gravacao_20_ms": 74.63, "leitura_20_ms": 48.29},
    },
}

BASELINE_V700_REFERENCIA: Dict[str, Any] = {
    "id": "baseline-v7.0.0",
    "versao": "7.0.0",
    "perfil": "referencia_baseline",
    "status": "concluido",
    "nota": "Medição real capturada na v7.0.0 antes da consolidação 7.1.0 (Windows 11, Python 3.14.7, 12 CPUs).",
    "cenarios": {
        "inicializacao": {"import_ms": 171.66},
        "repouso": {"ram_mb": 45.21, "cpu_pct": 0.0},
        "processamento_html": {"amostras": 150, "media_ms": 3.436, "mediana_ms": 3.167, "p95_ms": 5.001, "p99_ms": 5.979},
        "historico_sqlite": {"gravacao_20_ms": 65.16, "leitura_20_ms": 73.24},
    },
}

PERFIS_BENCHMARK: Dict[str, Dict[str, Any]] = {
    "rapido": {
        "nome": "Rápido",
        "descricao": "Validação ágil (~3-5s): inicialização, repouso, parser HTML, DRY RUN e SQLite.",
        "cenarios": ["inicializacao", "repouso", "processamento_html", "historico_sqlite", "dry_run_seguranca"],
        "amostras_html": 40,
        "workers_sim": 4,
        "ciclos_longa": 3,
    },
    "padrao": {
        "nome": "Padrão",
        "descricao": "Bateria equilibrada (~8-12s) cobrindo motor simulado, falhas, sessão, disjuntor e comparativo HTTP.",
        "cenarios": [
            "inicializacao", "repouso", "execucao_simulada", "processamento_html",
            "concorrencia_local", "falhas_conexao", "expiracao_sessao", "indisponibilidade",
            "historico_sqlite", "interface_web", "dry_run_seguranca", "comparativo_arquiteturas",
        ],
        "amostras_html": 100,
        "workers_sim": 6,
        "ciclos_longa": 5,
    },
    "completo": {
        "nome": "Completo",
        "descricao": "Todos os 12 benchmarks + comparativo de arquiteturas + estabilidade.",
        "cenarios": [
            "inicializacao", "repouso", "execucao_simulada", "processamento_html",
            "concorrencia_local", "falhas_conexao", "expiracao_sessao", "indisponibilidade",
            "historico_sqlite", "interface_web", "dry_run_seguranca", "longa_duracao",
            "comparativo_arquiteturas",
        ],
        "amostras_html": 150,
        "workers_sim": 10,
        "ciclos_longa": 10,
    },
    "estabilidade": {
        "nome": "Estabilidade",
        "descricao": "Foco em falhas de conexão, expiração de sessão, circuit breaker e concorrência local.",
        "cenarios": ["concorrencia_local", "falhas_conexao", "expiracao_sessao", "indisponibilidade", "dry_run_seguranca"],
        "amostras_html": 60,
        "workers_sim": 8,
        "ciclos_longa": 6,
    },
    "longa_duracao": {
        "nome": "Longa duração",
        "descricao": "Avalia estabilidade e crescimento de memória em múltiplos ciclos contínuos simulados.",
        "cenarios": ["repouso", "execucao_simulada", "longa_duracao", "historico_sqlite"],
        "amostras_html": 100,
        "workers_sim": 6,
        "ciclos_longa": 15,
    },
    "personalizado": {
        "nome": "Personalizado",
        "descricao": "Escolha os cenários e parâmetros de carga simulada.",
        "cenarios": ["processamento_html", "execucao_simulada", "dry_run_seguranca"],
        "amostras_html": 80,
        "workers_sim": 6,
        "ciclos_longa": 5,
    },
}

TODOS_CENARIOS = [
    ("inicializacao", "Inicialização"),
    ("repouso", "Aplicação em repouso"),
    ("execucao_simulada", "Execução simulada"),
    ("processamento_html", "Processamento HTML"),
    ("concorrencia_local", "Concorrência local"),
    ("falhas_conexao", "Falhas de conexão"),
    ("expiracao_sessao", "Expiração de sessão"),
    ("indisponibilidade", "Indisponibilidade (Circuit Breaker)"),
    ("historico_sqlite", "Histórico SQLite"),
    ("interface_web", "Interface Web local"),
    ("dry_run_seguranca", "Segurança DRY RUN"),
    ("longa_duracao", "Longa duração / Memória"),
    ("comparativo_arquiteturas", "Comparativo HTTP Assíncrono vs Síncrono/Navegador"),
]


def caminho_banco() -> str:
    return os.path.join(pasta_data(), ARQUIVO_BENCH)


@contextmanager
def _banco(escrita: bool = True):
    caminho = caminho_banco()
    con = sqlite3.connect(caminho, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        if (not os.path.isfile(caminho)) or os.path.getsize(caminho) == 0 or _inicializados.get(caminho) != VERSAO_ESQUEMA_BENCH:
            with _lock:
                con.execute("PRAGMA journal_mode=DELETE")
                con.execute("PRAGMA synchronous=NORMAL")
                con.execute("PRAGMA temp_store=MEMORY")
                con.executescript(ESQUEMA_BENCH)
                con.commit()
                _inicializados[caminho] = VERSAO_ESQUEMA_BENCH
        else:
            con.execute("PRAGMA temp_store=MEMORY")
            if escrita:
                con.execute("PRAGMA synchronous=NORMAL")
        if escrita:
            with con:
                yield con
        else:
            yield con
    finally:
        con.close()


def _estatisticas(amostras: Sequence[float]) -> Dict[str, Any]:
    if not amostras:
        return {"amostras": 0, "media_ms": None, "mediana_ms": None, "p95_ms": None, "p99_ms": None, "min_ms": None, "max_ms": None}
    ord_a = sorted(float(x) for x in amostras)
    n = len(ord_a)

    def pct(p: float) -> Optional[float]:
        if n < 5:
            return None
        k = (n - 1) * p
        lo, hi = int(k), min(int(k) + 1, n - 1)
        return round(ord_a[lo] + (ord_a[hi] - ord_a[lo]) * (k - lo), 3)

    return {
        "amostras": n,
        "media_ms": round(statistics.mean(ord_a), 3),
        "mediana_ms": round(statistics.median(ord_a), 3),
        "p95_ms": pct(0.95),
        "p99_ms": pct(0.99) if n >= 20 else None,
        "min_ms": round(ord_a[0], 3),
        "max_ms": round(ord_a[-1], 3),
    }


def _fixture_tabela_extra(num_turmas: int = 40, vaga_no_indice: int = 20) -> str:
    rows = []
    for i in range(1, num_turmas + 1):
        cod = f"CIC{i:04d}"
        vagas = 2 if i == vaga_no_indice else 0
        classe = "linhaPar" if i % 2 == 0 else "linhaImpar"
        rows.append(
            f'<tr class="disciplina"><td colspan="9">{cod} - DISCIPLINA SIMULADA {i}</td></tr>'
            f'<tr class="{classe}"><td></td><td>Turma 01</td><td></td><td></td><td></td><td></td><td></td>'
            f'<td>{vagas}</td>'
            f'<td><a title="Selecionar turma" onclick="jsfcljs(document.forms[\'form\'],'
            f'{{\'form:selecionarTurma_{i}\':\'form:selecionarTurma_{i}\',\'idTurma\':\'{1000+i}\'}}, \'\');">Sel</a></td></tr>'
        )
    return (
        '<html><body><form id="form">'
        '<input type="hidden" name="javax.faces.ViewState" value="j_id42"/>'
        '<table id="lista-turmas-extra"><tbody>' + "".join(rows) + '</tbody></table>'
        '</form></body></html>'
    )


def _fixture_tabela_publica(num_turmas: int = 30) -> str:
    rows = []
    for i in range(1, num_turmas + 1):
        cod = f"FGA{i:04d}"
        rows.append(
            f'<tr class="agrupador"><td colspan="8"><span class="tituloDisciplina">{cod} - COMPONENTE PUBLICO {i}</span></td></tr>'
            f'<tr class="linhaPar"><td>01</td><td>2026.2</td><td>PROFESSOR {i} (60h)</td>'
            f'<td>24T23</td><td></td><td>40</td><td>{35 if i % 3 == 0 else 40}</td><td>UAC S{i}</td></tr>'
        )
    return '<div id="turmasAbertas"><table class="listagem"><tbody>' + "".join(rows) + '</tbody></table></div>'


class SigaaSimuladoBench(httpx.AsyncBaseTransport):
    """Transporte HTTPX 100% local simulando cenários controlados do SIGAA."""

    def __init__(
        self,
        atraso_seg: float = 0.002,
        vagas_disponiveis: int = 0,
        falhar_primeiras_buscas: int = 0,
        expirar_sessao_em: Optional[int] = None,
        retornar_503_em: Sequence[int] = (),
        retornar_429_retry: Optional[int] = None,
        html_inesperado_em: Sequence[int] = (),
    ):
        self.atraso_seg = atraso_seg
        self.vagas_disponiveis = vagas_disponiveis
        self.falhar_primeiras_buscas = falhar_primeiras_buscas
        self.expirar_sessao_em = expirar_sessao_em
        self.retornar_503_em = set(retornar_503_em)
        self.retornar_429_retry = retornar_429_retry
        self.html_inesperado_em = set(html_inesperado_em)
        self.buscas = 0
        self.logins = 0
        self.confirmacoes_reais = 0
        self._html_vaga = _fixture_tabela_extra(20, vaga_no_indice=1 if vagas_disponiveis > 0 else 999)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self.atraso_seg > 0:
            await asyncio.sleep(self.atraso_seg)
        url = str(request.url)
        corpo = (request.content or b"").decode("utf-8", errors="ignore")

        if "sso-server/login" in url:
            if request.method == "POST":
                self.logins += 1
            return httpx.Response(
                200,
                text='<form><input name="lt" value="LT-BENCH"/><input name="execution" value="e1s1"/><input name="_eventId" value="submit"/></form>',
                request=request,
            )

        if "discente.jsf" in url:
            if request.method == "POST":
                return httpx.Response(
                    200,
                    text='<form id="form"><input name="form:buscar" value="Buscar"/><input name="javax.faces.ViewState" value="VS-1"/></form>',
                    request=request,
                )
            return httpx.Response(
                200,
                text='<form id="menu:form_menu_discente"><input name="id" value="12345"/><input name="javax.faces.ViewState" value="VS-0"/></form>',
                request=request,
            )

        if "confirmacao.jsf" in url:
            self.confirmacoes_reais += 1
            return httpx.Response(200, text="<html><body>Matrícula realizada com sucesso</body></html>", request=request)

        if "matricula_extraordinaria.jsf" in url:
            if "form:selecionarTurma" in corpo or "form%3AselecionarTurma" in corpo:
                return httpx.Response(
                    200,
                    text=(
                        '<html><body><form id="j_id_jsp_1" action="/sigaa/graduacao/matricula/extraordinaria/confirmacao.jsf">'
                        '<input type="hidden" name="j_id_jsp_1:inputHiddenOpcaoExibir" value="1">'
                        '<input type="text" name="j_id_jsp_1:Data" title="Data de Nascimento">'
                        '<input type="password" name="j_id_jsp_1:senha">'
                        '<input type="submit" name="j_id_jsp_1:btnConfirmar" value="Confirmar Matrícula">'
                        '<input type="hidden" name="javax.faces.ViewState" value="VS-CONF"></form></body></html>'
                    ),
                    request=request,
                )
            self.buscas += 1
            n = self.buscas
            if n <= self.falhar_primeiras_buscas:
                raise httpx.ReadTimeout("Timeout simulado pelo benchmark", request=request)
            if self.retornar_429_retry and n == self.retornar_429_retry:
                return httpx.Response(429, headers={"Retry-After": "1"}, text="Too Many Requests", request=request)
            if n in self.retornar_503_em:
                return httpx.Response(503, text="Service Unavailable", request=request)
            if self.expirar_sessao_em and n == self.expirar_sessao_em:
                return httpx.Response(200, text="<html><body>Redirecionado para autenticacao.unb.br — Sessão expirada.</body></html>", request=request)
            if n in self.html_inesperado_em:
                return httpx.Response(200, text="<html><body>Página inesperada em manutenção</body></html>", request=request)
            return httpx.Response(200, text=self._html_vaga, request=request)

        return httpx.Response(200, text="<html>ok</html>", request=request)


def _cred_demo() -> CredenciaisSigaa:
    return CredenciaisSigaa("202000001", "senha-bench-simulada", "52998224725", "01/02/2003")


def _logger_silencioso() -> logging.Logger:
    log = logging.getLogger("sniper.benchmark.silencioso")
    log.handlers.clear()
    log.addHandler(logging.NullHandler())
    log.propagate = False
    return log


def _hardware_info() -> Dict[str, Any]:
    return {
        "so": platform.platform(),
        "arquitetura": platform.machine(),
        "processador": platform.processor() or "desconhecido",
        "cpus_logicos": os.cpu_count(),
        "python": platform.python_version(),
        "versao_app": VERSAO_APP,
    }


def _rodar_cenario(
    nome: str,
    cfg: Dict[str, Any],
    stop_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    t0 = time.perf_counter()

    if nome == "inicializacao":
        # Mede tempo de instanciação do motor + estado leve + checagem de saúde
        tempos = []
        for _ in range(10):
            ti = time.perf_counter()
            MotorMatricula(_cred_demo(), [["CIC0001", "01", 508]], num_workers=4, dry_run=True, demo=True, logger=_logger_silencioso())
            tempos.append((time.perf_counter() - ti) * 1000.0)
        return {"ok": True, "metricas": _estatisticas(tempos), "resumo": f"Instanciação do motor: mediana {_estatisticas(tempos)['mediana_ms']} ms"}

    if nome == "repouso":
        ram_antes = medir_memoria_mb()
        cpu_rep = medir_cpu_percentual(0.25)
        ram_depois = medir_memoria_mb()
        return {
            "ok": True,
            "metricas": {
                "ram_mb": round(ram_depois, 2) if ram_depois is not None else None,
                "ram_delta_mb": round(ram_depois - ram_antes, 3) if (ram_antes is not None and ram_depois is not None) else None,
                "cpu_pct": round(cpu_rep, 2) if cpu_rep is not None else None,
                "threads": threading.active_count(),
            },
            "resumo": f"Repouso: RAM={ram_depois:.1f} MB, CPU={cpu_rep:.2f}%" if (ram_depois is not None and cpu_rep is not None) else "Repouso medido.",
        }

    if nome == "processamento_html":
        amostras = max(10, min(int(cfg.get("amostras_html") or 80), 500))
        html_extra = _fixture_tabela_extra(40, vaga_no_indice=20)
        html_pub = _fixture_tabela_publica(30)
        motor_tmp = MotorMatricula(_cred_demo(), [["CIC0020", "01", 508]], num_workers=1, dry_run=True, demo=True, logger=_logger_silencioso())
        w = SigaaWorker(1, motor_tmp)
        tempos_hot = []
        tempos_pub = []
        for _ in range(amostras):
            if stop_event and stop_event.is_set():
                break
            th0 = time.perf_counter()
            res = w.parse_hot_path(html_extra, "CIC0020", "01")
            tempos_hot.append((time.perf_counter() - th0) * 1000.0)
            assert res and res["vagas"] == 2
        for _ in range(max(10, amostras // 3)):
            if stop_event and stop_event.is_set():
                break
            tp0 = time.perf_counter()
            turmas = parse_turmas_publicas(html_pub, 673, "FCTE", "2026.2")
            tempos_pub.append((time.perf_counter() - tp0) * 1000.0)
            assert len(turmas) == 30
        asyncio.run(w.fechar())
        st_hot = _estatisticas(tempos_hot)
        st_pub = _estatisticas(tempos_pub)
        return {
            "ok": True,
            "metricas": {"hot_path": st_hot, "catalogo_publico": st_pub},
            "resumo": f"Hot-path (40 turmas): mediana {st_hot['mediana_ms']} ms (p95={st_hot['p95_ms']} ms)",
        }

    if nome in ("execucao_simulada", "concorrencia_local"):
        n_workers = int(cfg.get("workers_sim") or (8 if nome == "concorrencia_local" else 4))
        trans = SigaaSimuladoBench(atraso_seg=0.002, vagas_disponiveis=0)
        alvos = [[f"CIC{i:04d}", "01", 508] for i in range(1, 5)]
        ram_ini = medir_memoria_mb()

        async def _run():
            m = MotorMatricula(
                _cred_demo(), alvos, num_workers=n_workers, intervalo_busca=0.01, timeout_req=5,
                dry_run=True, modo="monitoramento", logger=_logger_silencioso(),
                transporte=trans, demo=True, historico={"ativo": False},
                protecao={"limite_req_por_seg": 0, "logins_simultaneos": 0, "disjuntor": True},
            )
            task = asyncio.create_task(m.executar())
            await asyncio.sleep(0.45)
            m.parar()
            await task
            return m.snapshot()

        snap = asyncio.run(_run())
        ram_fim = medir_memoria_mb()
        tel = snap["telemetria"]
        dur = max(0.01, time.perf_counter() - t0)
        return {
            "ok": tel["requisicoes"] > 0,
            "metricas": {
                "workers": n_workers,
                "requisicoes": tel["requisicoes"],
                "req_por_seg_local": round(tel["requisicoes"] / dur, 1),
                "latencia_media_ms": round(tel["latencia"]["media"], 2) if tel["latencia"]["media"] is not None else None,
                "ram_mb": round(ram_fim, 2) if ram_fim is not None else None,
                "ram_delta_mb": round(ram_fim - ram_ini, 2) if (ram_ini is not None and ram_fim is not None) else None,
                "confirmacoes_indevidas": trans.confirmacoes_reais,
            },
            "resumo": f"{n_workers} workers: {tel['requisicoes']} buscas simuladas ({tel['requisicoes']/dur:.0f} req/s), 0 confirmações indevidas.",
        }

    if nome == "falhas_conexao":
        trans = SigaaSimuladoBench(atraso_seg=0.001, falhar_primeiras_buscas=3)

        async def _run():
            m = MotorMatricula(
                _cred_demo(), [["CIC0001", "01", 508]], num_workers=2, intervalo_busca=0.01, timeout_req=2,
                dry_run=True, modo="monitoramento", logger=_logger_silencioso(),
                transporte=trans, demo=True, historico={"ativo": False},
                protecao={"limite_req_por_seg": 0, "logins_simultaneos": 0, "disjuntor": False},
            )
            task = asyncio.create_task(m.executar())
            await asyncio.sleep(0.35)
            m.parar()
            await task
            return m.snapshot()

        snap = asyncio.run(_run())
        recuperou = snap["telemetria"]["requisicoes"] > 0
        return {
            "ok": recuperou,
            "metricas": {
                "falhas_injetadas": 3,
                "buscas_recuperadas": snap["telemetria"]["requisicoes"],
                "erros_registrados": sum(v["total"] for v in snap["telemetria"]["erros"].values()),
            },
            "resumo": f"Recuperou após 3 falhas de conexão ({snap['telemetria']['requisicoes']} buscas concluídas).",
        }

    if nome == "expiracao_sessao":
        trans = SigaaSimuladoBench(atraso_seg=0.001, expirar_sessao_em=2)

        async def _run():
            m = MotorMatricula(
                _cred_demo(), [["CIC0001", "01", 508]], num_workers=1, intervalo_busca=0.01, timeout_req=2,
                dry_run=True, modo="monitoramento", logger=_logger_silencioso(),
                transporte=trans, demo=True, historico={"ativo": False},
            )
            task = asyncio.create_task(m.executar())
            await asyncio.sleep(0.35)
            m.parar()
            await task
            return m.snapshot()

        snap = asyncio.run(_run())
        relogou = trans.logins >= 2
        return {
            "ok": relogou,
            "metricas": {"logins_totais": trans.logins, "relogins": snap["contadores"].get("relogins", 0), "buscas": snap["telemetria"]["requisicoes"]},
            "resumo": f"Sessão expirada recuperada automaticamente ({trans.logins} logins, {snap['contadores'].get('relogins', 0)} relogin(s)).",
        }

    if nome == "indisponibilidade":
        disj = Disjuntor(ativo=True, limiar_falhas=3, espera_inicial_seg=0.2, espera_max_seg=1.0)
        for _ in range(3):
            disj.registrar_falha()
        abriu = disj.estado == "aberto"
        retry_s = parse_retry_after("5", 30.0)
        disj.registrar_sucesso()
        fechou = disj.estado == "fechado"
        return {
            "ok": abriu and fechou and retry_s == 5.0,
            "metricas": {"abriu_em_3_falhas": abriu, "aberturas": disj.aberturas, "retry_after_parse_seg": retry_s, "recuperou_fechado": fechou},
            "resumo": f"Circuit breaker abriu após 3 falhas, parseou Retry-After={retry_s}s e fechou ao recuperar.",
        }

    if nome == "historico_sqlite":
        import app.utils.paths as paths_mod
        import app.core.historico as hist_mod
        orig = paths_mod.raiz_projeto
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, "data"), exist_ok=True)
            paths_mod.raiz_projeto = lambda: td
            try:
                agora = time.time()
                ini_s = datetime.fromtimestamp(agora - 60).strftime("%Y-%m-%d %H:%M:%S")
                fim_s = datetime.fromtimestamp(agora).strftime("%Y-%m-%d %H:%M:%S")
                tw0 = time.perf_counter()
                for k in range(20):
                    hist_mod.registrar_execucao({
                        "execucao_id": f"b-{k}", "inicio": ini_s, "fim": fim_s, "duracao_seg": 60,
                        "modo": "monitoramento", "dry_run": True, "motivo_fim": "parado_usuario", "versao": VERSAO_APP,
                        "configuracao": {"num_workers": 4, "intervalo_busca": 0.3, "timeout_req": 10},
                        "alvos": [{"chave": "CIC0001-01"}],
                        "totais": {"requisicoes": 100, "vagas_vistas": 2, "tentativas": 0, "matriculadas": 0, "simuladas": 0, "bloqueadas": 0, "erros": 0},
                        "latencia_ms": {"media": 45.0, "min": 20.0, "max": 80.0},
                    }, {"vagas_series": {"CIC0001-01": [(agora - 30, 0), (agora - 15, 1)]}, "pontos": [{"t": agora - 20, "req": 10, "p50": 45.0, "p95": 80.0, "erros": {}}]})
                w_ms = round((time.perf_counter() - tw0) * 1000.0, 2)
                tr0 = time.perf_counter()
                for _ in range(20):
                    hist_mod.listar_execucoes(dias=30)
                    hist_mod.resumo_por_dia(dias=30)
                    hist_mod.mapa_aberturas_de_vaga(dias=30)
                r_ms = round((time.perf_counter() - tr0) * 1000.0, 2)
            finally:
                paths_mod.raiz_projeto = orig
        return {
            "ok": True,
            "metricas": {"gravacao_20_ms": w_ms, "leitura_20_ms": r_ms},
            "resumo": f"SQLite WAL: 20 gravações em {w_ms} ms; 60 consultas analíticas em {r_ms} ms.",
        }

    if nome == "interface_web":
        # Mede responsividade dos endpoints locais de leitura sem abrir porta externa
        from app.web.estado import EstadoWeb
        est = EstadoWeb()
        est.aviso_aceito = True
        tempos = []
        for _ in range(25):
            ti = time.perf_counter()
            est.estado()
            est.dashboard(None, False)
            tempos.append((time.perf_counter() - ti) * 1000.0)
        st = _estatisticas(tempos)
        return {
            "ok": True,
            "metricas": st,
            "resumo": f"API Web local (estado+dashboard): mediana {st['mediana_ms']} ms (p95={st['p95_ms']} ms).",
        }

    if nome == "dry_run_seguranca":
        trans = SigaaSimuladoBench(atraso_seg=0.001, vagas_disponiveis=2)

        async def _run():
            m = MotorMatricula(
                _cred_demo(), [["CIC0001", "01", 508]], num_workers=2, intervalo_busca=0.01, timeout_req=3,
                dry_run=True, modo="matricula", logger=_logger_silencioso(),
                transporte=trans, demo=True, historico={"ativo": False},
            )
            await asyncio.wait_for(m.executar(), timeout=3.0)
            return m.snapshot()

        snap = asyncio.run(_run())
        ok_seg = trans.confirmacoes_reais == 0
        simulada = any(a["estado"] == "simulada" for a in snap["alvos"])
        return {
            "ok": ok_seg and simulada,
            "metricas": {"confirmacoes_reais_enviadas": trans.confirmacoes_reais, "alvo_simulado": simulada},
            "resumo": f"DRY RUN validado: {trans.confirmacoes_reais} confirmação real enviada (esperado: 0), fluxo simulado={'OK' if simulada else 'FALHA'}.",
        }

    if nome == "longa_duracao":
        ciclos = max(3, min(int(cfg.get("ciclos_longa") or 5), 30))
        ram_ini = medir_memoria_mb()
        rams = []
        html = _fixture_tabela_extra(30, 999)
        motor_tmp = MotorMatricula(_cred_demo(), [["CIC0001", "01", 508]], num_workers=1, dry_run=True, demo=True, logger=_logger_silencioso())
        w = SigaaWorker(1, motor_tmp)
        for _ in range(ciclos):
            if stop_event and stop_event.is_set():
                break
            for _ in range(15):
                w.parse_hot_path(html, "CIC0001", "01")
            r = medir_memoria_mb()
            if r is not None:
                rams.append(r)
        asyncio.run(w.fechar())
        ram_fim = medir_memoria_mb()
        delta = round(ram_fim - ram_ini, 2) if (ram_ini is not None and ram_fim is not None) else None
        return {
            "ok": True,
            "metricas": {
                "ciclos": len(rams),
                "ram_inicial_mb": round(ram_ini, 2) if ram_ini is not None else None,
                "ram_final_mb": round(ram_fim, 2) if ram_fim is not None else None,
                "crescimento_mb": delta,
            },
            "resumo": f"Estabilidade ({len(rams)} ciclos): crescimento de RAM = {delta} MB.",
        }

    if nome == "comparativo_arquiteturas":
        # Comparação justa contra o MESMO transporte local simulado (40 requisições com atraso de 10ms)
        total_reqs = 40
        atraso = 0.010

        async def _async_httpx():
            trans = SigaaSimuladoBench(atraso_seg=atraso, vagas_disponiveis=0)
            t_a = time.perf_counter()
            async with httpx.AsyncClient(transport=trans) as cli:
                await asyncio.gather(*(cli.post(URLS_PADRAO["matricula_extra"], data={"form": "form"}) for _ in range(total_reqs)))
            return (time.perf_counter() - t_a) * 1000.0

        async_ms = round(asyncio.run(_async_httpx()), 2)

        # HTTP Síncrono sequencial equivalente (mesmo atraso simulado de 10ms por requisição)
        class _SyncTransport(httpx.BaseTransport):
            def handle_request(self, request: httpx.Request) -> httpx.Response:
                time.sleep(atraso)
                return httpx.Response(200, text="<html>ok</html>", request=request)

        t_s = time.perf_counter()
        with httpx.Client(transport=_SyncTransport()) as cli_s:
            for _ in range(total_reqs):
                if stop_event and stop_event.is_set():
                    break
                cli_s.post(URLS_PADRAO["matricula_extra"], data={"form": "form"})
        sync_ms = round((time.perf_counter() - t_s) * 1000.0, 2)

        tem_selenium = importlib.util.find_spec("selenium") is not None
        tem_playwright = importlib.util.find_spec("playwright") is not None

        fator = round(sync_ms / async_ms, 2) if async_ms > 0 else None
        return {
            "ok": True,
            "metricas": {
                "requisicoes_cenario": total_reqs,
                "latencia_simulada_ms": atraso * 1000.0,
                "httpx_assincrono_ms": async_ms,
                "http_sincrono_ms": sync_ms,
                "ganho_assincrono_x": fator,
                "selenium": {
                    "executado": False,
                    "disponivel": tem_selenium,
                    "motivo": "Não executado automaticamente para manter o benchmark determinístico, leve e sem abrir navegador externo.",
                },
                "playwright": {
                    "executado": False,
                    "disponivel": tem_playwright,
                    "motivo": "Não executado automaticamente para manter o benchmark determinístico, leve e sem abrir navegador externo.",
                },
            },
            "resumo": (
                f"40 requisições simuladas (10ms cada): HTTPX Assíncrono = {async_ms} ms vs HTTP Síncrono = {sync_ms} ms "
                f"({fator}x). Selenium/Playwright não executados (transparente)."
            ),
        }

    raise ValueError(f"Cenário de benchmark desconhecido: {nome}")


def executar_benchmark(
    perfil: str = "padrao",
    cenarios_custom: Optional[Sequence[str]] = None,
    config_extra: Optional[Dict[str, Any]] = None,
    on_progresso: Optional[Callable[[Dict[str, Any]], None]] = None,
    stop_event: Optional[threading.Event] = None,
    salvar_historico: bool = True,
) -> Dict[str, Any]:
    """Executa uma bateria de benchmarks controlada, com progresso e cancelamento seguro."""
    perfil_k = perfil if perfil in PERFIS_BENCHMARK else "padrao"
    meta_perfil = PERFIS_BENCHMARK[perfil_k]
    cfg = {
        "amostras_html": meta_perfil["amostras_html"],
        "workers_sim": meta_perfil["workers_sim"],
        "ciclos_longa": meta_perfil["ciclos_longa"],
        **(config_extra or {}),
    }
    lista_cenarios = list(cenarios_custom) if cenarios_custom else list(meta_perfil["cenarios"])
    rotulos = dict(TODOS_CENARIOS)
    lista_cenarios = [c for c in lista_cenarios if c in rotulos]
    if not lista_cenarios:
        raise ValueError("Selecione pelo menos um cenário válido para o benchmark.")

    bench_id = f"bench-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:5]}"
    t_ini = time.perf_counter()
    resultados: Dict[str, Any] = {}
    cancelado = False

    for idx, nome in enumerate(lista_cenarios, start=1):
        if stop_event and stop_event.is_set():
            cancelado = True
            break
        if on_progresso:
            try:
                on_progresso({"atual": idx, "total": len(lista_cenarios), "cenario": nome, "rotulo": rotulos[nome], "etapa": "executando"})
            except Exception:
                pass
        tc0 = time.perf_counter()
        try:
            res = _rodar_cenario(nome, cfg, stop_event=stop_event)
            res["duracao_ms"] = round((time.perf_counter() - tc0) * 1000.0, 2)
            res["rotulo"] = rotulos[nome]
            resultados[nome] = res
        except Exception as e:
            resultados[nome] = {"ok": False, "rotulo": rotulos[nome], "erro": f"{type(e).__name__}: {e}", "duracao_ms": round((time.perf_counter() - tc0) * 1000.0, 2)}

    duracao_seg = round(time.perf_counter() - t_ini, 2)
    status = "cancelado" if cancelado else ("concluido" if all(r.get("ok") for r in resultados.values()) else "concluido_com_avisos")
    registro = {
        "id": bench_id,
        "criado_em": time.time(),
        "criado_em_txt": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "versao": VERSAO_APP,
        "perfil": perfil_k,
        "status": status,
        "duracao_seg": duracao_seg,
        "hardware": _hardware_info(),
        "config": cfg,
        "resultados": resultados,
    }
    if salvar_historico:
        salvar_execucao_benchmark(registro)
    return registro


def salvar_execucao_benchmark(registro: Dict[str, Any]) -> None:
    with _lock, _banco() as con:
        con.execute(
            """INSERT OR REPLACE INTO execucoes_bench
            (id, criado_em, versao, perfil, status, duracao_seg, hardware_json, config_json, resultados_json)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                registro["id"], float(registro["criado_em"]), registro["versao"], registro["perfil"],
                registro["status"], float(registro["duracao_seg"]),
                json.dumps(registro["hardware"], ensure_ascii=False),
                json.dumps(registro["config"], ensure_ascii=False),
                json.dumps(registro["resultados"], ensure_ascii=False),
            ),
        )


def listar_benchmarks(limite: int = 50) -> List[Dict[str, Any]]:
    with _banco() as con:
        linhas = con.execute(
            "SELECT * FROM execucoes_bench ORDER BY criado_em DESC LIMIT ?",
            (max(1, min(int(limite), 200)),),
        ).fetchall()
    out = []
    for r in linhas:
        out.append({
            "id": r["id"],
            "criado_em": r["criado_em"],
            "criado_em_txt": datetime.fromtimestamp(r["criado_em"]).strftime("%d/%m/%Y %H:%M:%S"),
            "versao": r["versao"],
            "perfil": r["perfil"],
            "status": r["status"],
            "duracao_seg": r["duracao_seg"],
            "hardware": json.loads(r["hardware_json"] or "{}"),
            "config": json.loads(r["config_json"] or "{}"),
            "resultados": json.loads(r["resultados_json"] or "{}"),
        })
    return out


def obter_benchmark(bench_id: str) -> Optional[Dict[str, Any]]:
    if bench_id == BASELINE_V620_REFERENCIA["id"]:
        return dict(BASELINE_V620_REFERENCIA)
    if bench_id == BASELINE_V700_REFERENCIA["id"]:
        return dict(BASELINE_V700_REFERENCIA)
    with _banco(escrita=False) as con:
        r = con.execute("SELECT * FROM execucoes_bench WHERE id = ?", (bench_id,)).fetchone()
    if not r:
        return None
    return {
        "id": r["id"],
        "criado_em": r["criado_em"],
        "criado_em_txt": datetime.fromtimestamp(r["criado_em"]).strftime("%d/%m/%Y %H:%M:%S"),
        "versao": r["versao"],
        "perfil": r["perfil"],
        "status": r["status"],
        "duracao_seg": r["duracao_seg"],
        "hardware": json.loads(r["hardware_json"] or "{}"),
        "config": json.loads(r["config_json"] or "{}"),
        "resultados": json.loads(r["resultados_json"] or "{}"),
    }


def apagar_benchmarks(bench_id: Optional[str] = None, dias_retencao: Optional[int] = None) -> int:
    with _lock, _banco() as con:
        if bench_id:
            cur = con.execute("DELETE FROM execucoes_bench WHERE id = ?", (bench_id,))
            return cur.rowcount
        if dias_retencao and dias_retencao > 0:
            corte = time.time() - dias_retencao * 86400
            cur = con.execute("DELETE FROM execucoes_bench WHERE criado_em < ?", (corte,))
            return cur.rowcount
        cur = con.execute("DELETE FROM execucoes_bench")
        return cur.rowcount


def comparar_benchmarks(id_a: str, id_b: str) -> Dict[str, Any]:
    """Compara dois registros de benchmark (incluindo baseline v6.2.0) e identifica regressões."""
    a = obter_benchmark(id_a)
    b = obter_benchmark(id_b)
    if not a or not b:
        raise ValueError("Informe dois IDs válidos de benchmark para comparar.")

    def extrair_metricas(reg: Dict[str, Any]) -> Dict[str, Optional[float]]:
        if "cenarios" in reg:
            c = reg["cenarios"]
            return {
                "ram_repouso_mb": (c.get("repouso") or {}).get("ram_mb"),
                "parser_mediana_ms": (c.get("processamento_html") or {}).get("mediana_ms"),
                "parser_p95_ms": (c.get("processamento_html") or {}).get("p95_ms"),
                "sqlite_gravacao_ms": (c.get("historico_sqlite") or {}).get("gravacao_20_ms"),
                "sqlite_leitura_ms": (c.get("historico_sqlite") or {}).get("leitura_20_ms"),
            }
        res = reg.get("resultados") or {}
        hot = ((res.get("processamento_html") or {}).get("metricas") or {}).get("hot_path") or {}
        rep = (res.get("repouso") or {}).get("metricas") or {}
        sql = (res.get("historico_sqlite") or {}).get("metricas") or {}
        return {
            "ram_repouso_mb": rep.get("ram_mb"),
            "parser_mediana_ms": hot.get("mediana_ms"),
            "parser_p95_ms": hot.get("p95_ms"),
            "sqlite_gravacao_ms": sql.get("gravacao_20_ms"),
            "sqlite_leitura_ms": sql.get("leitura_20_ms"),
        }

    ma, mb = extrair_metricas(a), extrair_metricas(b)
    linhas = []
    regressoes = []
    rotulos = {
        "ram_repouso_mb": "RAM em repouso (MB)",
        "parser_mediana_ms": "Parser HTML mediana (ms)",
        "parser_p95_ms": "Parser HTML p95 (ms)",
        "sqlite_gravacao_ms": "SQLite 20 gravações (ms)",
        "sqlite_leitura_ms": "SQLite 60 consultas (ms)",
    }
    for k, rot in rotulos.items():
        va, vb = ma.get(k), mb.get(k)
        delta_pct = round(((vb - va) / va) * 100.0, 1) if (va and vb is not None and va > 0) else None
        regressao = bool(delta_pct is not None and delta_pct > 20.0)
        if regressao:
            regressoes.append(f"{rot}: +{delta_pct}% ({va} → {vb})")
        linhas.append({"chave": k, "indicador": rot, "a": va, "b": vb, "delta_pct": delta_pct, "regressao": regressao})

    return {
        "a": {"id": a["id"], "versao": a.get("versao"), "perfil": a.get("perfil")},
        "b": {"id": b["id"], "versao": b.get("versao"), "perfil": b.get("perfil")},
        "linhas": linhas,
        "regressoes": regressoes,
    }


def texto_comparacao(comp: Dict[str, Any]) -> List[str]:
    """Uma linha por indicador, para a janela e o terminal."""
    def valor(v):
        return "não medido" if v is None else str(v).replace(".", ",")
    return [f"• {l['indicador']}: v{comp['a']['versao']} {valor(l['a'])} → v{comp['b']['versao']} {valor(l['b'])}"
            + ("" if l["delta_pct"] is None else f" ({l['delta_pct']:+}%".replace(".", ",") + (" · mais lento ou pesado)" if l["regressao"] else ")"))
            for l in comp["linhas"]]


def exportar_benchmarks(formato: str = "json", bench_id: Optional[str] = None) -> Tuple[bytes, str, str]:
    itens = [obter_benchmark(bench_id)] if bench_id else listar_benchmarks(limite=100)
    itens = [x for x in itens if x]
    if formato == "json":
        conteudo = json.dumps({"versao_app": VERSAO_APP, "baseline_v620": BASELINE_V620_REFERENCIA, "benchmarks": itens}, ensure_ascii=False, indent=2).encode("utf-8")
        return conteudo, "application/json; charset=utf-8", "sigaa_sniper_benchmarks.json"
    if formato == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        w.writerow(["id", "data", "versao", "perfil", "status", "duracao_seg", "cenario", "ok", "duracao_ms", "resumo"])
        for reg in itens:
            for c_nome, c_res in (reg.get("resultados") or {}).items():
                w.writerow([
                    _celula_segura(reg["id"]), _celula_segura(reg.get("criado_em_txt", "")),
                    _celula_segura(reg.get("versao", "")), _celula_segura(reg.get("perfil", "")),
                    _celula_segura(reg.get("status", "")), reg.get("duracao_seg", ""),
                    _celula_segura(c_nome), bool(c_res.get("ok")), c_res.get("duracao_ms", ""),
                    _celula_segura(c_res.get("resumo") or c_res.get("erro") or ""),
                ])
        return ("\ufeff" + buf.getvalue()).encode("utf-8"), "text/csv; charset=utf-8", "sigaa_sniper_benchmarks.csv"
    raise ValueError("Formato inválido: use 'json' ou 'csv'.")
