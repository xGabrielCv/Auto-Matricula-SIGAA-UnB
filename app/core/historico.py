"""
Histórico local de execuções (Fase 3 — sugestão 060).

Antes, toda análise morria com a sessão: os painéis zeravam ao reabrir o
programa e o log rotativo não permite consultas por período. Agora, ao fim de
cada execução, o motor grava aqui (SQLite da biblioteca padrão, em
data/historico.db):

  - execucoes       → uma linha por execução (o resumo da sugestão 048 + totais);
  - leituras_vagas  → mudanças na quantidade de vagas de cada disciplina;
  - series_minuto   → buscas, tempo de resposta e erros agregados por minuto.

É isso que alimenta a tela Histórico: dias/períodos (022/024), comparação
entre execuções (025), mapa de calor de quando vagas abrem (028) e exportação
(049).

Regras:
  - Só UMA gravação por execução, no encerramento — nada é escrito durante o
    laço de busca (sem custo no caminho quente). Se o programa cair no meio,
    aquela execução não entra no histórico (o marcador de encerramento anormal
    continua avisando).
  - Nunca guarda credenciais: só códigos de disciplina, contagens e tempos.
  - Retenção configurável (settings["historico"]["dias_retencao"]).
"""
from __future__ import annotations

import csv
import io
import logging
import json
import os
import sqlite3
import threading
import time
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from app.utils.paths import pasta_data

ARQUIVO = "historico.db"
VERSAO_ESQUEMA = 2
_lock = threading.RLock()
# Os resumos antigos (data/relatorios/) são importados uma vez por sessão do
# programa — e nunca de novo depois de "Apagar histórico" na mesma sessão.
_importacao_feita = False
_bancos_inicializados: Dict[str, int] = {}

COLUNAS_LISTA_EXEC = (
    "id, inicio, fim, duracao_seg, modo, dry_run, motivo_fim, versao, num_workers, "
    "intervalo_busca, timeout_req, requisicoes, vagas_vistas, tentativas, matriculadas, "
    "simuladas, bloqueadas, erros, latencia_media, latencia_min, latencia_max, disciplinas"
)

ESQUEMA = """
CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT);
CREATE TABLE IF NOT EXISTS execucoes (
    id TEXT PRIMARY KEY, inicio REAL NOT NULL, fim REAL, duracao_seg REAL, modo TEXT, dry_run INTEGER,
    motivo_fim TEXT, versao TEXT, num_workers INTEGER, intervalo_busca REAL, timeout_req INTEGER,
    requisicoes INTEGER, vagas_vistas INTEGER, tentativas INTEGER, matriculadas INTEGER, simuladas INTEGER,
    bloqueadas INTEGER, erros INTEGER, latencia_media REAL, latencia_min REAL, latencia_max REAL,
    disciplinas TEXT, resumo_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_execucoes_inicio ON execucoes(inicio);
CREATE TABLE IF NOT EXISTS leituras_vagas (
    execucao_id TEXT NOT NULL, chave TEXT NOT NULL, t REAL NOT NULL, vagas INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_leituras_t ON leituras_vagas(t);
CREATE INDEX IF NOT EXISTS idx_leituras_cob ON leituras_vagas(execucao_id, chave, t, vagas);
CREATE INDEX IF NOT EXISTS idx_leituras_chave_t ON leituras_vagas(chave, t, vagas);
CREATE TABLE IF NOT EXISTS series_minuto (
    execucao_id TEXT NOT NULL, t REAL NOT NULL, req INTEGER, p50 REAL, p95 REAL, erros_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_series_exec ON series_minuto(execucao_id, t);
"""

DIAS_SEMANA = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]


def _fim_do_resumo(resumo: Dict[str, Any]) -> Optional[float]:
    """Instante (epoch) em que a execução terminou, a partir do CONTEÚDO do resumo (não do mtime do arquivo, que cópias e réplicas renovam)."""
    for campo in ("fim", "inicio"):
        valor = resumo.get(campo)
        if valor:
            try:
                return datetime.strptime(valor, "%Y-%m-%d %H:%M:%S").timestamp()
            except (TypeError, ValueError):
                continue
    return None


def caminho_banco() -> str:
    return os.path.join(pasta_data(), ARQUIVO)


def _abrir(escrita: bool = False) -> sqlite3.Connection:
    caminho = caminho_banco()
    existe = os.path.isfile(caminho)
    tamanho = os.path.getsize(caminho) if existe else 0
    precisa_init = (not existe) or tamanho == 0 or _bancos_inicializados.get(caminho) != VERSAO_ESQUEMA
    conexao = sqlite3.connect(caminho, timeout=10)
    conexao.row_factory = sqlite3.Row
    try:
        if precisa_init:
            with _lock:
                # DELETE + synchronous=NORMAL elimina o overhead de checkpoint/unmap WAL
                # por conexão curta no Windows NTFS (~2x mais rápido em leituras e gravações)
                # preservando atomicidade e integridade ACID.
                conexao.execute("PRAGMA journal_mode=DELETE")
                conexao.execute("PRAGMA synchronous=NORMAL")
                conexao.execute("PRAGMA temp_store=MEMORY")
                conexao.executescript(ESQUEMA)
                # Remove índices redundantes de versões anteriores quando migrando banco existente
                conexao.execute("DROP INDEX IF EXISTS idx_leituras_exec")
                conexao.execute("DROP INDEX IF EXISTS idx_leituras_exec_chave_t")
                conexao.execute("INSERT OR REPLACE INTO meta (chave, valor) VALUES ('versao_esquema', ?)", (str(VERSAO_ESQUEMA),))
                conexao.commit()
                _bancos_inicializados[caminho] = VERSAO_ESQUEMA
        elif escrita:
            conexao.execute("PRAGMA synchronous=NORMAL")
            conexao.execute("PRAGMA temp_store=MEMORY")
        else:
            conexao.execute("PRAGMA temp_store=MEMORY")
    except BaseException:
        _bancos_inicializados.pop(caminho, None)
        conexao.close()
        raise
    return conexao


def _conectar(escrita: bool = False) -> sqlite3.Connection:
    """Desde a 6.1.0: um banco corrompido (queda de energia, arquivo trocado) não derruba
    as telas. O arquivo danificado é guardado como historico.db.corrompido-<data>
    (nada é apagado) e um banco novo, vazio, é criado no lugar."""
    try:
        return _abrir(escrita=escrita)
    except sqlite3.DatabaseError as e:
        if "locked" in str(e).lower():
            raise
        caminho = caminho_banco()
        _bancos_inicializados.pop(caminho, None)
        destino = f"{caminho}.corrompido-{time.strftime('%Y%m%d_%H%M%S')}"
        try:
            os.replace(caminho, destino)
            for sufixo in ("-wal", "-shm"):
                if os.path.exists(caminho + sufixo):
                    try:
                        os.remove(caminho + sufixo)
                    except OSError:
                        pass
        except OSError:
            raise e
        logging.getLogger("sniper").warning(
            f"Histórico ilegível ({type(e).__name__}): guardado em {os.path.basename(destino)} e recriado vazio.")
        return _abrir(escrita=escrita)


@contextmanager
def _banco(escrita: bool = True):
    """Conexão que sempre é FECHADA ao sair (no Windows, uma conexão esquecida
    aberta impede apagar o arquivo). Para leituras puras (`escrita=False`), evita
    o overhead de transação implícita."""
    conexao = _conectar(escrita=escrita)
    try:
        if escrita:
            with conexao:
                yield conexao
        else:
            yield conexao
    except sqlite3.DatabaseError as e:
        if "locked" in str(e).lower():
            raise
        # Caso a corrupção só seja detectada durante a primeira query em leitura
        conexao.close()
        caminho = caminho_banco()
        _bancos_inicializados.pop(caminho, None)
        destino = f"{caminho}.corrompido-{time.strftime('%Y%m%d_%H%M%S')}"
        try:
            os.replace(caminho, destino)
            for sufixo in ("-wal", "-shm"):
                if os.path.exists(caminho + sufixo):
                    try:
                        os.remove(caminho + sufixo)
                    except OSError:
                        pass
        except OSError:
            raise e
        raise
    finally:
        try:
            conexao.close()
        except Exception:
            pass


def _agregar_por_minuto(pontos: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Pontos por segundo → um ponto por minuto (req somado, p50 médio, p95 máximo, erros somados)."""
    baldes: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for p in pontos:
        baldes[int(p["t"] // 60)].append(p)
    saida = []
    for minuto in sorted(baldes):
        grupo = baldes[minuto]
        p50 = [p["p50"] for p in grupo if p.get("p50") is not None]
        p95 = [p["p95"] for p in grupo if p.get("p95") is not None]
        erros: Dict[str, int] = defaultdict(int)
        for p in grupo:
            for cat, n in (p.get("erros") or {}).items():
                erros[cat] += n
        saida.append({"t": minuto * 60.0, "req": sum(p["req"] for p in grupo),
                      "p50": (sum(p50) / len(p50)) if p50 else None, "p95": max(p95) if p95 else None,
                      "erros": dict(erros)})
    return saida


def registrar_execucao(resumo: Dict[str, Any], telemetria: Optional[Dict[str, Any]] = None, dias: Optional[int] = None) -> bool:
    """Grava uma execução encerrada. Idempotente (regravar o mesmo id substitui). Com `dias`, nada VENCIDO entra: uma execução que terminou antes
    do corte não é gravada e, numa execução longa, só os pontos dentro da janela são gravados (o início antigo não ressuscita dados vencidos)."""
    if not resumo or not resumo.get("execucao_id"):
        return False
    limite = time.time() - dias * 86400 if dias and dias > 0 else None
    if limite is not None:
        terminou = _fim_do_resumo(resumo)
        if terminou is not None and terminou < limite:
            return False
    tel = telemetria or {}
    t = resumo.get("totais", {})
    lat = resumo.get("latencia_ms", {})
    cfg = resumo.get("configuracao", {})
    inicio = datetime.strptime(resumo["inicio"], "%Y-%m-%d %H:%M:%S").timestamp()
    fim = datetime.strptime(resumo["fim"], "%Y-%m-%d %H:%M:%S").timestamp() if resumo.get("fim") else None
    disciplinas = ",".join(a["chave"] for a in resumo.get("alvos", []))
    with _lock, _banco() as con:
        eid = resumo["execucao_id"]
        for tabela in ("leituras_vagas", "series_minuto"):
            con.execute(f"DELETE FROM {tabela} WHERE execucao_id = ?", (eid,))  # noqa: S608 — nome fixo
        con.execute(
            """INSERT OR REPLACE INTO execucoes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (eid, inicio, fim, resumo.get("duracao_seg"), resumo.get("modo"), int(bool(resumo.get("dry_run"))),
             resumo.get("motivo_fim"), resumo.get("versao"), cfg.get("num_workers"), cfg.get("intervalo_busca"),
             cfg.get("timeout_req"), t.get("requisicoes", 0), t.get("vagas_vistas", 0), t.get("tentativas", 0),
             t.get("matriculadas", 0), t.get("simuladas", 0), t.get("bloqueadas", 0), t.get("erros", 0),
             lat.get("media"), lat.get("min"), lat.get("max"), disciplinas, json.dumps(resumo, ensure_ascii=False)),
        )
        leituras = [(eid, chave, float(ts), int(v)) for chave, serie in (tel.get("vagas_series") or {}).items() for ts, v in serie
                    if limite is None or float(ts) >= limite]
        con.executemany("INSERT INTO leituras_vagas VALUES (?,?,?,?)", leituras)
        rollup = tel.get("series_minuto_rollup")
        base_minutos = rollup if rollup else _agregar_por_minuto(tel.get("pontos") or [])
        minutos = [m for m in base_minutos if limite is None or m["t"] >= limite]
        con.executemany("INSERT INTO series_minuto VALUES (?,?,?,?,?,?)",
                        [(eid, m["t"], m["req"], m["p50"], m["p95"], json.dumps(m["erros"])) for m in minutos])
    return True


def aplicar_retencao(dias: int, agora: Optional[float] = None) -> int:
    """Preserva a escolha local (0 = sem corte) e usa a data de encerramento.
    Podam-se também os pontos vencidos de execuções longas, preservando o resumo recente.
    """
    if not dias or dias <= 0:
        return 0
    limite = (agora if agora is not None else time.time()) - dias * 86400
    with _lock, _banco() as con:
        ids = [r["id"] for r in con.execute("SELECT id FROM execucoes WHERE COALESCE(fim, inicio) < ?", (limite,))]
        for eid in ids:
            for tabela in ("leituras_vagas", "series_minuto", "execucoes"):
                coluna = "id" if tabela == "execucoes" else "execucao_id"
                con.execute(f"DELETE FROM {tabela} WHERE {coluna} = ?", (eid,))  # noqa: S608 — nomes fixos
        con.execute("DELETE FROM leituras_vagas WHERE t < ?", (limite,))
        con.execute("DELETE FROM series_minuto WHERE t < ?", (limite,))
        for tabela in ("leituras_vagas", "series_minuto"):
            con.execute(f"DELETE FROM {tabela} WHERE execucao_id NOT IN (SELECT id FROM execucoes)")  # noqa: S608 — nomes fixos
    return len(ids)


def apagar_tudo() -> None:
    global _importacao_feita
    _importacao_feita = True
    with _lock:
        caminho = caminho_banco()
        _bancos_inicializados.pop(caminho, None)
        for arq in (caminho, caminho + "-wal", caminho + "-shm"):
            try:
                os.remove(arq)
            except FileNotFoundError:
                pass
    from app.core import auditoria
    auditoria.registrar("historico_apagado")


def importar_relatorios_antigos(forcar: bool = False) -> int:
    """Traz para o banco os resumos JSON de data/relatorios/ que ainda não estão
    nele (execuções gravadas antes de o histórico existir). Sem séries por minuto.
    Só age na primeira chamada da sessão (`forcar=True` ignora isso)."""
    global _importacao_feita
    if _importacao_feita and not forcar:
        return 0
    _importacao_feita = True
    from app.core.relatorios import listar_relatorios
    with _banco() as con:
        existentes = {r["id"] for r in con.execute("SELECT id FROM execucoes")}
    novos = 0
    from app.core.config import carregar_settings
    dias = carregar_settings()["historico"]["dias_retencao"]
    for resumo in listar_relatorios():
        if resumo.get("execucao_id") not in existentes:
            try:
                if registrar_execucao(resumo, dias=dias):
                    novos += 1
            except (KeyError, ValueError, sqlite3.Error):
                continue
    return novos


# ── Consultas ─────────────────────────────────────────────────────────────

def _filtro(dias: Optional[int], disciplina: Optional[str]) -> tuple:
    condicoes, parametros = [], []
    if dias:
        condicoes.append("inicio >= ?")
        parametros.append(time.time() - dias * 86400)
    if disciplina:
        condicoes.append("(',' || disciplinas || ',') LIKE ?")
        parametros.append(f"%,{disciplina},%")
    return (" WHERE " + " AND ".join(condicoes)) if condicoes else "", parametros


def listar_execucoes(dias: Optional[int] = None, disciplina: Optional[str] = None, limite: int = 500) -> List[Dict[str, Any]]:
    onde, parametros = _filtro(dias, disciplina)
    with _banco(escrita=False) as con:
        linhas = con.execute(
            f"SELECT {COLUNAS_LISTA_EXEC} FROM execucoes{onde} ORDER BY inicio DESC LIMIT ?",  # noqa: S608 — só placeholders
            (*parametros, limite),
        ).fetchall()
    saida = []
    for r in linhas:
        item = {k: r[k] for k in r.keys()}
        item["dry_run"] = bool(item["dry_run"])
        item["disciplinas"] = [d for d in (item["disciplinas"] or "").split(",") if d]
        item["buscas_por_seg"] = (item["requisicoes"] / item["duracao_seg"]) if item["duracao_seg"] else None
        item["taxa_erro"] = (item["erros"] / item["requisicoes"]) if item["requisicoes"] else None
        saida.append(item)
    return saida


def obter_execucao(execucao_id: str) -> Optional[Dict[str, Any]]:
    with _banco(escrita=False) as con:
        r = con.execute("SELECT * FROM execucoes WHERE id = ?", (execucao_id,)).fetchone()
        if not r:
            return None
        series = [{"t": s["t"], "req": s["req"], "p50": s["p50"], "p95": s["p95"], "erros": json.loads(s["erros_json"] or "{}")}
                  for s in con.execute("SELECT t, req, p50, p95, erros_json FROM series_minuto WHERE execucao_id = ? ORDER BY t", (execucao_id,))]
        vagas: Dict[str, List] = defaultdict(list)
        for lv in con.execute("SELECT chave, t, vagas FROM leituras_vagas WHERE execucao_id = ? ORDER BY t", (execucao_id,)):
            vagas[lv["chave"]].append([lv["t"], lv["vagas"]])
    return {"resumo": json.loads(r["resumo_json"]), "series_minuto": series, "vagas_series": dict(vagas),
            "inicio": r["inicio"], "fim": r["fim"]}


def resumo_por_dia(dias: Optional[int] = None, disciplina: Optional[str] = None) -> List[Dict[str, Any]]:
    """Totais por dia (sugestão 022): agregados diretamente no SQLite sem carregar `resumo_json`."""
    onde, parametros = _filtro(dias, disciplina)
    sql = (
        f"SELECT strftime('%Y-%m-%d', inicio, 'unixepoch', 'localtime') AS dia, "
        f"COUNT(*) AS execucoes, "
        f"SUM(COALESCE(duracao_seg, 0)) / 3600.0 AS horas, "
        f"SUM(COALESCE(requisicoes, 0)) AS buscas, "
        f"SUM(COALESCE(vagas_vistas, 0)) AS vagas_vistas, "
        f"SUM(COALESCE(erros, 0)) AS erros, "
        f"SUM(COALESCE(matriculadas, 0)) AS matriculadas, "
        f"SUM(COALESCE(simuladas, 0)) AS simuladas "
        f"FROM execucoes{onde} GROUP BY dia ORDER BY dia ASC"
    )
    with _banco(escrita=False) as con:
        linhas = con.execute(sql, parametros).fetchall()
    return [
        {
            "dia": r["dia"],
            "execucoes": int(r["execucoes"] or 0),
            "horas": round(float(r["horas"] or 0.0), 2),
            "buscas": int(r["buscas"] or 0),
            "vagas_vistas": int(r["vagas_vistas"] or 0),
            "erros": int(r["erros"] or 0),
            "matriculadas": int(r["matriculadas"] or 0),
            "simuladas": int(r["simuladas"] or 0),
        }
        for r in linhas
    ]


def texto_graficos(dias: Optional[int] = None, disciplina: Optional[str] = None) -> str:
    """Os gráficos do histórico em texto, para o terminal: barras por dia e mapa de dia × hora."""
    por_dia = resumo_por_dia(dias, disciplina)[-21:]
    if not por_dia:
        return "Nenhuma execução no período."
    maior = max(d["vagas_vistas"] for d in por_dia) or 1
    linhas: List[str] = ["Vagas vistas e horas monitoradas por dia"]
    for d in por_dia:
        barra = "█" * max(1, round(30 * d["vagas_vistas"] / maior)) + " " if d["vagas_vistas"] else ""
        linhas.append(f"  {d['dia'][8:]}/{d['dia'][5:7]}  {barra}{d['vagas_vistas']} vaga(s), {d['horas']:.1f} h".replace(".", ","))
    linhas.append("")
    mapa = mapa_aberturas_de_vaga(dias, disciplina)
    linhas.append("Quando as vagas abriram (dia da semana × hora)")
    if not mapa["total"]:
        return "\n".join([*linhas, "  Nenhuma abertura registrada no período."])
    maior = max(max(linha) for linha in mapa["matriz"])
    linhas.append("       " + "".join(f"{h:02d}h   " for h in range(0, 24, 3)))
    for nome, linha in zip(mapa["dias"], mapa["matriz"]):
        linhas.append(f"  {nome[:3]:<3}  " + "".join(("·" if not v else "░▒▓█"[min(3, (4 * v - 1) // maior)]) * 2 for v in linha))
    linhas.append(f"  · nenhuma   ░▒▓█ de poucas a muitas (o mais escuro = {maior})")
    return "\n".join(linhas)


def mapa_aberturas_de_vaga(dias: Optional[int] = None, disciplina: Optional[str] = None) -> Dict[str, Any]:
    """Sugestão 028: quantas vezes uma vaga ABRIU (0 → >0, ou primeira leitura já
    com vaga) em cada dia da semana × hora. Usa índice coberto `idx_leituras_cob`."""
    condicoes, parametros = [], []
    if dias:
        condicoes.append("t >= ?")
        parametros.append(time.time() - dias * 86400)
    if disciplina:
        condicoes.append("chave = ?")
        parametros.append(disciplina)
    onde = (" WHERE " + " AND ".join(condicoes)) if condicoes else ""
    matriz = [[0] * 24 for _ in range(7)]
    total = 0
    with _banco(escrita=False) as con:
        anterior: Dict[tuple, int] = {}
        for lv in con.execute(f"SELECT execucao_id, chave, t, vagas FROM leituras_vagas{onde} ORDER BY execucao_id, chave, t",  # noqa: S608
                              parametros):
            chave = (lv[0], lv[1])
            antes = anterior.get(chave, 0)
            vagas_val = lv[3]
            if vagas_val > 0 and antes <= 0:
                quando = datetime.fromtimestamp(lv[2])
                matriz[quando.weekday()][quando.hour] += 1
                total += 1
            anterior[chave] = vagas_val
    return {"dias": DIAS_SEMANA, "horas": list(range(24)), "matriz": matriz, "total": total}


def comparar(ids: List[str]) -> List[Dict[str, Any]]:
    """Sugestão 025: execuções lado a lado em uma única conexão SQLite (sem N+1)."""
    ids_limpos = [str(i) for i in ids if i]
    if not ids_limpos:
        return []
    ph = ",".join("?" for _ in ids_limpos)
    with _banco(escrita=False) as con:
        rows_exec = {
            r["id"]: r
            for r in con.execute(f"SELECT id, inicio, resumo_json FROM execucoes WHERE id IN ({ph})", ids_limpos)  # noqa: S608
        }
        series_por_id: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for s in con.execute(
            f"SELECT execucao_id, t, p50 FROM series_minuto WHERE execucao_id IN ({ph}) ORDER BY execucao_id, t",  # noqa: S608
            ids_limpos,
        ):
            series_por_id[s[0]].append({"t": s[1], "p50": s[2]})

    saida = []
    for eid in ids_limpos:
        r = rows_exec.get(eid)
        if not r:
            continue
        resumo = json.loads(r["resumo_json"])
        inicio = r["inicio"]
        duracao = resumo.get("duracao_seg")
        reqs = (resumo.get("totais") or {}).get("requisicoes") or 0
        erros = (resumo.get("totais") or {}).get("erros") or 0
        lat_media = (resumo.get("latencia_ms") or {}).get("media")
        saida.append({
            "id": eid, "resumo": resumo, "indicadores": {
                "duracao_seg": duracao, "num_workers": resumo["configuracao"].get("num_workers"),
                "intervalo_busca": resumo["configuracao"].get("intervalo_busca"),
                "buscas_por_seg": (reqs / duracao) if duracao else None, "latencia_media": lat_media,
                "taxa_erro": (erros / reqs) if reqs else None, "vagas_vistas": resumo["totais"].get("vagas_vistas"),
                "tentativas": resumo["totais"].get("tentativas"), "erros": erros,
            },
            # O balde do 1º minuto começa antes do início exato: nunca "minutos negativos".
            "latencia_por_minuto": [[round(max(0.0, (s["t"] - inicio) / 60), 2), s["p50"]] for s in series_por_id.get(eid, ())],
        })
    return saida


# ── Exportação (sugestão 049) ─────────────────────────────────────────────

def _celula_segura(valor: Any) -> Any:
    """Evita injeção de fórmula ao abrir o CSV no Excel/Sheets."""
    if isinstance(valor, str) and valor[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + valor
    return valor


def para_csv(linhas: List[Dict[str, Any]], colunas: List[str]) -> str:
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";", lineterminator="\r\n")  # ";" abre direto no Excel em português
    escritor.writerow(colunas)
    for linha in linhas:
        escritor.writerow([_celula_segura(linha.get(c)) for c in colunas])
    return "﻿" + saida.getvalue()  # BOM: acentos corretos no Excel


COLUNAS_EXECUCOES = ["id", "inicio_txt", "duracao_seg", "modo", "dry_run", "motivo_fim", "num_workers", "intervalo_busca",
                     "requisicoes", "vagas_vistas", "tentativas", "matriculadas", "simuladas", "bloqueadas", "erros",
                     "latencia_media", "disciplinas_txt"]


def exportar_execucoes(formato: str, dias: Optional[int] = None, disciplina: Optional[str] = None) -> str:
    execucoes = listar_execucoes(dias, disciplina, limite=100000)
    for e in execucoes:
        e["inicio_txt"] = datetime.fromtimestamp(e["inicio"]).strftime("%Y-%m-%d %H:%M:%S")
        e["disciplinas_txt"] = " ".join(e["disciplinas"])
    if formato == "json":
        return json.dumps(execucoes, ensure_ascii=False, indent=2)
    return para_csv(execucoes, COLUNAS_EXECUCOES)


def texto_comparar(ids: List[str]) -> str:
    """Duas execuções lado a lado, para a janela e o terminal."""
    itens = comparar(ids)
    if len(itens) != 2:
        return "Escolha duas execuções do histórico para comparar."

    def numero(valor: Any, casas: int = 0, sufixo: str = "") -> str:
        return "—" if valor is None else f"{valor:.{casas}f}{sufixo}".replace(".", ",")
    linhas = [f"{'':<26}{'A':>18}{'B':>18}"]
    inicio = [datetime.strptime(i["resumo"]["inicio"], "%Y-%m-%d %H:%M:%S").strftime("%d/%m/%Y %H:%M") for i in itens]
    linhas.append(f"{'Início':<26}{inicio[0]:>18}{inicio[1]:>18}")
    for rotulo, chave, casas, fator, sufixo in (
            ("Duração", "duracao_seg", 0, 1 / 60, " min"), ("Workers", "num_workers", 0, 1, ""),
            ("Intervalo entre buscas", "intervalo_busca", 2, 1, " s"), ("Buscas por segundo", "buscas_por_seg", 1, 1, ""),
            ("Tempo de resposta médio", "latencia_media", 0, 1, " ms"), ("Taxa de erro", "taxa_erro", 1, 100, "%"),
            ("Vagas vistas", "vagas_vistas", 0, 1, ""), ("Tentativas de matrícula", "tentativas", 0, 1, ""), ("Erros", "erros", 0, 1, "")):
        a, b = (i["indicadores"].get(chave) for i in itens)
        linhas.append(f"{rotulo:<26}" + "".join(f"{numero(None if v is None else v * fator, casas, sufixo):>18}" for v in (a, b)))
    return "\n".join(linhas)


def exportar_leituras_vagas(formato: str, dias: Optional[int] = None, disciplina: Optional[str] = None) -> str:
    condicoes, parametros = [], []
    if dias:
        condicoes.append("t >= ?")
        parametros.append(time.time() - dias * 86400)
    if disciplina:
        condicoes.append("chave = ?")
        parametros.append(disciplina)
    onde = (" WHERE " + " AND ".join(condicoes)) if condicoes else ""
    with _banco() as con:
        linhas = [{"execucao_id": r["execucao_id"], "disciplina": r["chave"],
                   "horario": datetime.fromtimestamp(r["t"]).strftime("%Y-%m-%d %H:%M:%S"), "vagas": r["vagas"]}
                  for r in con.execute(f"SELECT * FROM leituras_vagas{onde} ORDER BY t", parametros)]  # noqa: S608
    if formato == "json":
        return json.dumps(linhas, ensure_ascii=False, indent=2)
    return para_csv(linhas, ["execucao_id", "disciplina", "horario", "vagas"])


def disciplinas_no_historico() -> List[str]:
    with _banco(escrita=False) as con:
        com_leituras = {r[0] for r in con.execute("SELECT DISTINCT chave FROM leituras_vagas")}
        cadastradas = {
            d
            for r in con.execute("SELECT disciplinas FROM execucoes WHERE disciplinas != ''")
            for d in (r[0] or "").split(",")
            if d
        }
    return sorted(com_leituras | cadastradas)


# ── Janelas prováveis de vaga (Fase 6 — sugestão 091) ─────────────────────

MIN_ABERTURAS_JANELA = 5
COBERTURA_JANELA = 0.7


def _aberturas(dias: Optional[int], disciplina: Optional[str]) -> Dict[str, List[datetime]]:
    """Momentos em que uma vaga surgiu (0 → >0), por disciplina."""
    condicoes, parametros = [], []
    if dias:
        condicoes.append("t >= ?")
        parametros.append(time.time() - dias * 86400)
    if disciplina:
        condicoes.append("chave = ?")
        parametros.append(disciplina)
    onde = (" WHERE " + " AND ".join(condicoes)) if condicoes else ""
    saida: Dict[str, List[datetime]] = {}
    with _banco(escrita=False) as con:
        anterior: Dict[tuple, int] = {}
        for lv in con.execute(f"SELECT execucao_id, chave, t, vagas FROM leituras_vagas{onde} ORDER BY execucao_id, chave, t",  # noqa: S608
                              parametros):
            chave = (lv[0], lv[1])
            vagas_val = lv[3]
            if vagas_val > 0 and anterior.get(chave, 0) <= 0:
                saida.setdefault(lv[1], []).append(datetime.fromtimestamp(lv[2]))
            anterior[chave] = vagas_val
    return saida


def _menor_faixa(contagem: List[int], alvo: float) -> tuple:
    """Menor faixa de horas contíguas (sem dar a volta na meia-noite) com pelo menos `alvo` aberturas."""
    melhor = (0, 23)
    for inicio in range(24):
        soma = 0
        for fim in range(inicio, 24):
            soma += contagem[fim]
            if soma >= alvo:
                if fim - inicio < melhor[1] - melhor[0]:
                    melhor = (inicio, fim)
                break
    return melhor


def janelas_provaveis(dias: int = 14, disciplina: str = "") -> List[Dict[str, Any]]:
    """Por disciplina: a menor faixa de horário que concentrou ~70% das vagas que
    surgiram no período, com uma sugestão de janela diária (035). É estatística do
    próprio histórico, nunca garantia de vaga."""
    resultado = []
    for chave, momentos in sorted(_aberturas(dias, disciplina or None).items()):
        total = len(momentos)
        item: Dict[str, Any] = {"disciplina": chave, "aberturas": total}
        if total < MIN_ABERTURAS_JANELA:
            item.update(suficiente=False, texto=f"{chave}: só {total} abertura(s) de vaga nos últimos {dias} dias — "
                                                "poucos dados para apontar um horário.")
            resultado.append(item)
            continue
        contagem = [0] * 24
        for m in momentos:
            contagem[m.hour] += 1
        inicio, fim = _menor_faixa(contagem, COBERTURA_JANELA * total)
        dentro = sum(contagem[inicio:fim + 1])
        pct = round(100 * dentro / total)
        dias_semana = sorted({m.weekday() for m in momentos if inicio <= m.hour <= fim})
        janela_inicio = f"{max(0, inicio - 1):02d}:30" if inicio > 0 else "00:00"
        janela_fim = f"{fim + 1:02d}:30" if fim < 23 else "23:59"
        item.update(
            suficiente=True, inicio_h=inicio, fim_h=fim, porcentagem=pct, contagem_por_hora=contagem,
            texto=(f"Nos últimos {dias} dias, {pct}% das vagas de {chave} surgiram entre {inicio}h e {fim + 1}h "
                   f"({dentro} de {total})."),
            sugestao={"ativa": True, "inicio": janela_inicio, "fim": janela_fim, "dias": dias_semana},
        )
        resultado.append(item)
    return resultado
