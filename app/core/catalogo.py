"""
Catálogo acadêmico automático com cache local SQLite (SIGAA Sniper 7.0.0).

Permite pesquisar disciplinas e turmas da UnB por nome, código, departamento,
curso, professor, turma, semestre, horário/turno, campus, local e vagas — e
adicioná-las diretamente ao monitoramento ou ao planejamento sem precisar
decorar códigos.

Princípios:
  - Usa exclusivamente fontes públicas do SIGAA (`/sigaa/public/turmas/listar.jsf`),
    sem login e sem credenciais.
  - Cache local em `data/catalogo.db` (SQLite WAL) — funciona offline com a
    última versão válida preservada se uma atualização falhar ou for interrompida.
  - Nunca confunde disponibilidade em cache do catálogo com vagas confirmadas ao
    vivo: sempre expõe a data da última atualização e um indicador de obsolescência.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import threading
import time
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from bs4 import BeautifulSoup

from app.core.departamentos import DEPARTAMENTOS_REFERENCIA, listar_departamentos, nome_do_departamento
from app.core.horarios import humano as horario_humano
from app.core.horarios import limpar_codigo_horario, mascara_turnos, para_mascara
from app.core.protecao import Disjuntor, LimitadorTaxa, obter_limitador_global
from app.core.sigaa_session import SessaoPublicaSigaa
from app.utils.paths import pasta_data

ARQUIVO_CATALOGO = "catalogo.db"
VERSAO_ESQUEMA_CATALOGO = 1
TTL_PADRAO_HORAS = 24.0

_lock = threading.RLock()
_inicializados: Dict[str, int] = {}

ESQUEMA_CATALOGO = """
CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT);
CREATE TABLE IF NOT EXISTS turmas (
    codigo TEXT NOT NULL,
    turma TEXT NOT NULL,
    periodo TEXT NOT NULL,
    nome TEXT NOT NULL DEFAULT '',
    departamento_id INTEGER NOT NULL DEFAULT 0,
    departamento_nome TEXT NOT NULL DEFAULT '',
    curso TEXT NOT NULL DEFAULT '',
    professor TEXT NOT NULL DEFAULT '',
    horario TEXT NOT NULL DEFAULT '',
    horario_humano TEXT NOT NULL DEFAULT '',
    turnos TEXT NOT NULL DEFAULT '',
    campus TEXT NOT NULL DEFAULT '',
    local TEXT NOT NULL DEFAULT '',
    vagas_ofertadas INTEGER NOT NULL DEFAULT 0,
    vagas_ocupadas INTEGER NOT NULL DEFAULT 0,
    vagas_disponiveis INTEGER NOT NULL DEFAULT 0,
    status_vagas TEXT NOT NULL DEFAULT 'normal',
    prerequisitos TEXT NOT NULL DEFAULT '',
    corequisitos TEXT NOT NULL DEFAULT '',
    equivalencias TEXT NOT NULL DEFAULT '',
    creditos INTEGER NOT NULL DEFAULT 4,
    carga_horaria INTEGER NOT NULL DEFAULT 60,
    fonte TEXT NOT NULL DEFAULT 'sigaa_publico',
    atualizado_em REAL NOT NULL DEFAULT 0,
    busca_norm TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (codigo, turma, periodo)
);
CREATE INDEX IF NOT EXISTS idx_cat_codigo ON turmas(codigo);
CREATE INDEX IF NOT EXISTS idx_cat_depto ON turmas(departamento_id);
CREATE INDEX IF NOT EXISTS idx_cat_periodo ON turmas(periodo);
CREATE INDEX IF NOT EXISTS idx_cat_campus ON turmas(campus);
CREATE INDEX IF NOT EXISTS idx_cat_vagas ON turmas(vagas_disponiveis);
"""

_RE_ZEROS = re.compile(r"([A-Z]+)0+(\d)")
_RE_CARGA_DOCENTE = re.compile(r"\((\d+)\s*h\)", re.IGNORECASE)


def normalizar_texto(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode("ascii")
    return " ".join(sem_acento.upper().split())


def normalizar_codigo_compacto(codigo: str) -> str:
    """'CIC0004' -> 'CIC4', permitindo buscar 'cic4' e achar 'CIC0004'."""
    return _RE_ZEROS.sub(r"\1\2", normalizar_texto(codigo).replace(" ", ""))


def inferir_campus(local: str = "", departamento_nome: str = "", codigo: str = "") -> str:
    txt = normalizar_texto(f"{local} {departamento_nome} {codigo}")
    if any(k in txt for k in ("FGA", "FCTE", "GAMA", "UAC", "UED", "LDT")):
        return "Gama (FCTE/FGA)"
    if any(k in txt for k in ("FCE", "CEILANDIA", "FCTS")):
        return "Ceilândia (FCE/FCTS)"
    if any(k in txt for k in ("FUP", "PLANALTINA")):
        return "Planaltina (FUP)"
    if any(k in txt for k in ("REMOTO", "ONLINE", "EAD", "A DISTANCIA")):
        return "Remoto / EaD"
    return "Darcy Ribeiro"


def semestres_referencia(hoje: Optional[date] = None) -> Dict[str, Any]:
    """Identifica semestre vigente e próximo semestre na UnB."""
    d = hoje or date.today()
    ano = d.year
    if d.month <= 2:
        vigente = (ano - 1, 2)
        proximo = (ano, 1)
    elif d.month <= 7:
        vigente = (ano, 1)
        proximo = (ano, 2)
    else:
        vigente = (ano, 2)
        proximo = (ano + 1, 1)
    return {
        "vigente": f"{vigente[0]}.{vigente[1]}",
        "vigente_ano": vigente[0],
        "vigente_periodo": vigente[1],
        "proximo": f"{proximo[0]}.{proximo[1]}",
        "proximo_ano": proximo[0],
        "proximo_periodo": proximo[1],
    }


def caminho_banco() -> str:
    return os.path.join(pasta_data(), ARQUIVO_CATALOGO)


@contextmanager
def _banco(escrita: bool = True):
    caminho = caminho_banco()
    con = sqlite3.connect(caminho, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        precisa = (not os.path.isfile(caminho)) or os.path.getsize(caminho) == 0 or _inicializados.get(caminho) != VERSAO_ESQUEMA_CATALOGO
        if precisa:
            with _lock:
                con.execute("PRAGMA journal_mode=DELETE")
                con.execute("PRAGMA synchronous=NORMAL")
                con.execute("PRAGMA temp_store=MEMORY")
                con.executescript(ESQUEMA_CATALOGO)
                con.execute("INSERT OR IGNORE INTO meta (chave, valor) VALUES ('versao_esquema', ?)", (str(VERSAO_ESQUEMA_CATALOGO),))
                con.commit()
                _inicializados[caminho] = VERSAO_ESQUEMA_CATALOGO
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


def _limpar_docente(raw: str) -> Tuple[str, int]:
    """Extrai nomes de docentes e estima carga horária a partir de '(60h)'."""
    linhas = [p.strip() for p in (raw or "").splitlines() if p.strip()]
    horas = [int(m.group(1)) for m in _RE_CARGA_DOCENTE.finditer(raw or "")]
    ch = max(horas) if horas else 60
    nomes = [re.sub(r"\s*\(\d+\s*h\)", "", ln, flags=re.I).strip() for ln in linhas]
    nomes = [n for n in nomes if n]
    return " / ".join(dict.fromkeys(nomes)) or "A definir", ch


def _extrair_int(texto: str) -> Optional[int]:
    m = re.search(r"-?\d+", str(texto or ""))
    return int(m.group(0)) if m else None


def parse_turmas_publicas(
    html: str,
    departamento_id: int = 0,
    departamento_nome: str = "",
    periodo_padrao: str = "",
    fonte: str = "sigaa_publico",
) -> List[Dict[str, Any]]:
    """Parser endurecido da tabela pública `listar.jsf` do SIGAA UnB.

    Trata tabelas de 8 e 7 colunas, mescla sublinhas duplicadas/placeholder e
    sinaliza sobreocupação (`ocupadas > ofertadas`) sem gerar vagas negativas.
    """
    if not html or "<table" not in html.lower():
        return []
    soup = BeautifulSoup(html, "html.parser")
    div = soup.find("div", id="turmasAbertas")
    table = (div.find("table", class_="listagem") if div else None) or soup.find("table", class_="listagem") or soup.find("table")
    if table is None:
        return []

    depto_nome = departamento_nome or nome_do_departamento(departamento_id) or ""
    sem_default = periodo_padrao or semestres_referencia()["vigente"]
    agora = time.time()

    por_chave: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    cod_atual = ""
    nome_atual = ""

    for tr in table.find_all("tr"):
        if tr.find_parent("tfoot") or tr.find_parent("thead"):
            continue
        classes = tr.get("class") or []
        if "agrupador" in classes:
            texto = " ".join(tr.get_text(" ", strip=True).split())
            if " - " in texto:
                cod_atual, nome_atual = [p.strip() for p in texto.split(" - ", 1)]
                cod_atual = cod_atual.upper()
            continue

        tds = tr.find_all("td")
        if len(tds) < 7 or not cod_atual:
            continue

        turma_bruta = " ".join(tds[0].get_text(" ", strip=True).split())
        if not turma_bruta or turma_bruta.lower() in ("turma", "código", "codigo"):
            continue
        m_turma = re.search(r"\d+", turma_bruta)
        turma = m_turma.group(0).zfill(2) if m_turma else turma_bruta

        ano_periodo = " ".join(tds[1].get_text(" ", strip=True).split()) or sem_default
        docente, ch = _limpar_docente(tds[2].get_text("\n"))

        # Remove span/div .popUp de horário antes de pegar código curto
        td_hor = tds[3]
        for pop in td_hor.select(".popUp"):
            pop.decompose()
        horario_cod = limpar_codigo_horario(td_hor.get_text(" ", strip=True))

        if len(tds) >= 8:
            ofertadas = _extrair_int(tds[5].get_text(" ", strip=True))
            ocupadas = _extrair_int(tds[6].get_text(" ", strip=True))
            local = " ".join(tds[7].get_text(" ", strip=True).split())
        else:
            ofertadas = _extrair_int(tds[4].get_text(" ", strip=True))
            ocupadas = _extrair_int(tds[5].get_text(" ", strip=True))
            local = " ".join(tds[6].get_text(" ", strip=True).split())

        chave = (cod_atual, turma, ano_periodo)
        if chave in por_chave:
            # Mescla sublinha/placeholder (ex: segundo docente ou segundo local)
            existente = por_chave[chave]
            if docente and docente != "A definir" and docente not in existente["professor"]:
                existente["professor"] = f"{existente['professor']} / {docente}".strip(" /")
            if horario_cod and horario_cod not in existente["horario"]:
                existente["horario"] = f"{existente['horario']} {horario_cod}".strip()
                existente["horario_humano"] = horario_humano(existente["horario"])
                existente["turnos"] = "".join(sorted(mascara_turnos(existente["horario"])))
            if local and not existente["local"]:
                existente["local"] = local
            if ofertadas is not None and existente["vagas_ofertadas"] == 0:
                existente["vagas_ofertadas"] = max(0, ofertadas)
            if ocupadas is not None and existente["vagas_ocupadas"] == 0:
                existente["vagas_ocupadas"] = max(0, ocupadas)
            continue

        status_vagas = "normal"
        if ofertadas is None or ocupadas is None:
            v_of, v_oc, v_disp = max(0, ofertadas or 0), max(0, ocupadas or 0), 0
            status_vagas = "desconhecido"
        elif ocupadas > ofertadas:
            v_of, v_oc, v_disp = ofertadas, ocupadas, 0
            status_vagas = "sobrelotada"
        else:
            v_of, v_oc, v_disp = ofertadas, ocupadas, max(0, ofertadas - ocupadas)

        creditos = max(1, round(ch / 15)) if ch > 0 else 4
        campus = inferir_campus(local, depto_nome, cod_atual)
        h_hum = horario_humano(horario_cod)
        turnos = "".join(sorted(mascara_turnos(horario_cod)))
        busca_norm = normalizar_texto(f"{cod_atual} {normalizar_codigo_compacto(cod_atual)} {nome_atual} {docente} {depto_nome} {local} {campus} {turma}")

        por_chave[chave] = {
            "codigo": cod_atual,
            "turma": turma,
            "periodo": ano_periodo,
            "nome": nome_atual,
            "departamento_id": int(departamento_id),
            "departamento_nome": depto_nome,
            "curso": "",
            "professor": docente,
            "horario": horario_cod,
            "horario_humano": h_hum,
            "turnos": turnos,
            "campus": campus,
            "local": local or "A definir",
            "vagas_ofertadas": v_of,
            "vagas_ocupadas": v_oc,
            "vagas_disponiveis": v_disp,
            "status_vagas": status_vagas,
            "prerequisitos": "",
            "corequisitos": "",
            "equivalencias": "",
            "creditos": creditos,
            "carga_horaria": ch,
            "fonte": fonte,
            "atualizado_em": agora,
            "busca_norm": busca_norm,
        }

    return list(por_chave.values())


def salvar_turmas(turmas: Sequence[Dict[str, Any]], substituir_departamento: Optional[Tuple[int, str]] = None) -> int:
    """Salva turmas no SQLite de forma atômica. Se `substituir_departamento=(id_depto, periodo)`
    for passado e `turmas` não estiver vazio, substitui apenas aquele recorte preservando o resto."""
    if not turmas:
        return 0
    agora = time.time()
    linhas = []
    for t in turmas:
        cod = str(t["codigo"]).strip().upper()
        turma = str(t["turma"]).strip()
        periodo = str(t.get("periodo") or semestres_referencia()["vigente"]).strip()
        nome = str(t.get("nome") or "").strip()
        depto_id = int(t.get("departamento_id") or 0)
        depto_nome = str(t.get("departamento_nome") or nome_do_departamento(depto_id) or "").strip()
        curso = str(t.get("curso") or "").strip()
        prof = str(t.get("professor") or "A definir").strip()
        hor = limpar_codigo_horario(str(t.get("horario") or ""))
        h_hum = str(t.get("horario_humano") or horario_humano(hor))
        turnos = "".join(sorted(mascara_turnos(hor)))
        local = str(t.get("local") or "A definir").strip()
        campus = str(t.get("campus") or inferir_campus(local, depto_nome, cod)).strip()
        v_of = max(0, int(t.get("vagas_ofertadas") or 0))
        v_oc = max(0, int(t.get("vagas_ocupadas") or 0))
        v_disp = max(0, int(t.get("vagas_disponiveis") if t.get("vagas_disponiveis") is not None else max(0, v_of - v_oc)))
        status_v = str(t.get("status_vagas") or ("sobrelotada" if v_oc > v_of else "normal"))
        pre = str(t.get("prerequisitos") or "").strip()
        co = str(t.get("corequisitos") or "").strip()
        eq = str(t.get("equivalencias") or "").strip()
        cred = max(1, int(t.get("creditos") or 4))
        ch = max(15, int(t.get("carga_horaria") or cred * 15))
        fonte = str(t.get("fonte") or "sigaa_publico")
        ts = float(t.get("atualizado_em") or agora)
        bn = normalizar_texto(f"{cod} {normalizar_codigo_compacto(cod)} {nome} {prof} {depto_nome} {curso} {local} {campus} {turma}")
        linhas.append((
            cod, turma, periodo, nome, depto_id, depto_nome, curso, prof, hor, h_hum,
            turnos, campus, local, v_of, v_oc, v_disp, status_v, pre, co, eq, cred, ch, fonte, ts, bn
        ))

    with _lock, _banco() as con:
        if substituir_departamento:
            dep_id, per = substituir_departamento
            con.execute("DELETE FROM turmas WHERE departamento_id = ? AND periodo = ?", (int(dep_id), str(per)))
        con.executemany(
            """INSERT OR REPLACE INTO turmas (
                codigo, turma, periodo, nome, departamento_id, departamento_nome, curso, professor,
                horario, horario_humano, turnos, campus, local, vagas_ofertadas, vagas_ocupadas,
                vagas_disponiveis, status_vagas, prerequisitos, corequisitos, equivalencias,
                creditos, carga_horaria, fonte, atualizado_em, busca_norm
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            linhas,
        )
        con.execute("INSERT OR REPLACE INTO meta (chave, valor) VALUES ('ultima_atualizacao', ?)", (str(agora),))
        con.execute("INSERT OR REPLACE INTO meta (chave, valor) VALUES ('ultima_fonte', ?)", (str(turmas[0].get("fonte") or "sigaa_publico"),))
    return len(linhas)


def limpar_departamento_periodo(departamento_id: int, periodo: str) -> int:
    """Remove registros antigos de um `(departamento_id, periodo)` quando o SIGAA
    confirma explicitamente que não há turmas ofertadas naquele recorte."""
    with _lock, _banco() as con:
        cur = con.execute(
            "DELETE FROM turmas WHERE departamento_id = ? AND periodo = ?",
            (int(departamento_id), str(periodo).strip()),
        )
        con.execute("INSERT OR REPLACE INTO meta (chave, valor) VALUES ('ultima_atualizacao', ?)", (str(time.time()),))
        return int(cur.rowcount or 0)


def limpar_demo_catalogo() -> int:
    """Remove apenas turmas de demonstração preservando turmas reais do SIGAA."""
    with _lock, _banco() as con:
        cur = con.execute("DELETE FROM turmas WHERE fonte = 'demonstracao'")
        return int(cur.rowcount or 0)


def _status_em_conexao(con: sqlite3.Connection, ttl_horas: float = TTL_PADRAO_HORAS) -> Dict[str, Any]:
    sems = semestres_referencia()
    row_agg = con.execute(
        "SELECT COUNT(*), COUNT(DISTINCT codigo), "
        "COUNT(DISTINCT CASE WHEN departamento_id > 0 THEN departamento_id END), "
        "SUM(CASE WHEN fonte = 'demonstracao' THEN 1 ELSE 0 END) "
        "FROM turmas"
    ).fetchone()
    total = int(row_agg[0] or 0)
    disciplinas = int(row_agg[1] or 0)
    deptos = int(row_agg[2] or 0)
    qtd_demo = int(row_agg[3] or 0)
    periodos = [r[0] for r in con.execute("SELECT DISTINCT periodo FROM turmas ORDER BY periodo DESC")]
    campi = [r[0] for r in con.execute("SELECT DISTINCT campus FROM turmas WHERE campus != '' ORDER BY campus")]
    row_ts = con.execute("SELECT valor FROM meta WHERE chave = 'ultima_atualizacao'").fetchone()
    row_fonte = con.execute("SELECT valor FROM meta WHERE chave = 'ultima_fonte'").fetchone()

    ultima_ts = float(row_ts[0]) if row_ts and row_ts[0] else None
    idade_horas = round((time.time() - ultima_ts) / 3600.0, 2) if ultima_ts else None
    obsoleto = (ultima_ts is None) or (idade_horas is not None and idade_horas > float(ttl_horas))
    atualizado_txt = datetime.fromtimestamp(ultima_ts).strftime("%d/%m/%Y %H:%M") if ultima_ts else None

    return {
        "total_turmas": total,
        "total_disciplinas": disciplinas,
        "total_departamentos": deptos,
        "turmas_demo": qtd_demo,
        "contem_demo": qtd_demo > 0,
        "apenas_demo": total > 0 and qtd_demo == total,
        "periodos": periodos,
        "campi": campi,
        "semestre_vigente": sems["vigente"],
        "proximo_semestre": sems["proximo"],
        "ultima_atualizacao_ts": ultima_ts,
        "ultima_atualizacao": atualizado_txt,
        "idade_horas": idade_horas,
        "obsoleto": obsoleto,
        "ttl_horas": ttl_horas,
        "fonte": row_fonte[0] if row_fonte else None,
        "aviso_vagas_cache": (
            "As vagas exibidas no catálogo vêm do cache local — para confirmar disponibilidade "
            "em tempo real antes de operar, atualize o catálogo ou inicie o monitoramento."
        ),
    }


def status_catalogo(ttl_horas: float = TTL_PADRAO_HORAS) -> Dict[str, Any]:
    """Resumo do estado do cache do catálogo (idade, obsolescência, totais)."""
    with _banco() as con:
        return _status_em_conexao(con, ttl_horas=ttl_horas)


def buscar_catalogo(
    q: str = "",
    codigo: str = "",
    departamento_id: Optional[int] = None,
    curso: str = "",
    professor: str = "",
    turma: str = "",
    periodo: str = "",
    turno: str = "",
    campus: str = "",
    local: str = "",
    apenas_com_vagas: bool = False,
    ordenar_por: str = "codigo",
    ordem: str = "asc",
    limite: int = 100,
    offset: int = 0,
    ttl_horas: float = TTL_PADRAO_HORAS,
) -> Dict[str, Any]:
    """Pesquisa local rápida (funciona 100% offline) com filtros múltiplos e ordenação."""
    conds: List[str] = []
    params: List[Any] = []

    if q and q.strip():
        termos = normalizar_texto(q).split()
        for termo in termos[:6]:
            compacto = normalizar_codigo_compacto(termo)
            if compacto != termo:
                conds.append("(busca_norm LIKE ? OR busca_norm LIKE ?)")
                params.extend([f"%{termo}%", f"%{compacto}%"])
            else:
                conds.append("busca_norm LIKE ?")
                params.append(f"%{termo}%")
    if codigo and codigo.strip():
        cod_n = normalizar_texto(codigo).replace(" ", "")
        conds.append("(codigo LIKE ? OR busca_norm LIKE ?)")
        params.extend([f"%{cod_n}%", f"%{normalizar_codigo_compacto(cod_n)}%"])
    if departamento_id:
        conds.append("departamento_id = ?")
        params.append(int(departamento_id))
    if curso and curso.strip():
        conds.append("UPPER(curso) LIKE ?")
        params.append(f"%{normalizar_texto(curso)}%")
    if professor and professor.strip():
        conds.append("busca_norm LIKE ?")
        params.append(f"%{normalizar_texto(professor)}%")
    if turma and turma.strip():
        t_clean = re.sub(r"\D", "", turma.strip())
        if t_clean:
            conds.append("(turma = ? OR turma = ?)")
            params.extend([t_clean, t_clean.zfill(2)])
        else:
            conds.append("UPPER(turma) = ?")
            params.append(turma.strip().upper())
    if periodo and periodo.strip():
        conds.append("periodo = ?")
        params.append(periodo.strip())
    if turno and turno.strip():
        t_chr = turno.strip().upper()[:1]
        if t_chr in ("M", "T", "N"):
            conds.append("turnos LIKE ?")
            params.append(f"%{t_chr}%")
    if campus and campus.strip():
        conds.append("UPPER(campus) LIKE ?")
        params.append(f"%{normalizar_texto(campus)}%")
    if local and local.strip():
        conds.append("UPPER(local) LIKE ?")
        params.append(f"%{normalizar_texto(local)}%")
    if apenas_com_vagas:
        conds.append("vagas_disponiveis > 0")

    onde = (" WHERE " + " AND ".join(conds)) if conds else ""
    colunas_ordem = {
        "codigo": "codigo",
        "nome": "nome",
        "vagas_disponiveis": "vagas_disponiveis",
        "vagas": "vagas_disponiveis",
        "professor": "professor",
        "departamento": "departamento_nome",
        "horario": "horario",
        "periodo": "periodo",
    }
    col = colunas_ordem.get(ordenar_por, "codigo")
    direcao = "DESC" if str(ordem).lower() == "desc" else "ASC"
    limite_n = max(1, min(int(limite or 100), 500))
    offset_n = max(0, int(offset or 0))

    with _banco() as con:
        total = con.execute(f"SELECT COUNT(*) FROM turmas{onde}", params).fetchone()[0]  # noqa: S608
        linhas = con.execute(
            f"SELECT * FROM turmas{onde} ORDER BY {col} {direcao}, codigo ASC, turma ASC LIMIT ? OFFSET ?",  # noqa: S608
            (*params, limite_n, offset_n),
        ).fetchall()
        st = _status_em_conexao(con, ttl_horas=ttl_horas)

    itens = []
    for r in linhas:
        d = {k: r[k] for k in r.keys() if k != "busca_norm"}
        d["vagas_em_cache"] = True
        d["dados_antigos"] = st["obsoleto"]
        d["eh_demo"] = str(d.get("fonte") or "").lower() == "demonstracao"
        itens.append(d)

    return {
        "total": total,
        "itens": itens,
        "limite": limite_n,
        "offset": offset_n,
        "status": st,
    }


def obter_turmas_por_codigo(codigo: str, periodo: str = "") -> List[Dict[str, Any]]:
    cod = normalizar_texto(codigo).replace(" ", "")
    params: List[Any] = [cod]
    extra = ""
    if periodo:
        extra = " AND periodo = ?"
        params.append(periodo.strip())
    with _banco() as con:
        linhas = con.execute(
            f"SELECT * FROM turmas WHERE codigo = ?{extra} ORDER BY turma ASC",  # noqa: S608
            params,
        ).fetchall()
    return [{k: r[k] for k in r.keys() if k != "busca_norm"} for r in linhas]


async def atualizar_catalogo_sigaa(
    departamentos_ids: Sequence[int],
    ano: Optional[int] = None,
    periodo: Optional[int] = None,
    nivel: str = "G",
    on_progresso: Optional[Callable[[Dict[str, Any]], None]] = None,
    stop_event: Optional[threading.Event] = None,
    opcoes_cliente: Optional[Dict[str, Any]] = None,
    limite_req_por_seg: float = 2.0,
) -> Dict[str, Any]:
    """Atualiza o catálogo local a partir do portal público do SIGAA de maneira
    controlada (rate-limited + circuit breaker), preservando dados anteriores em
    caso de falha ou cancelamento."""
    sems = semestres_referencia()
    ano_n = int(ano or sems["vigente_ano"])
    per_n = int(periodo or sems["vigente_periodo"])
    periodo_str = f"{ano_n}.{per_n}"

    lista_ids = list(dict.fromkeys(int(d) for d in departamentos_ids if int(d) > 0))
    if not lista_ids:
        raise ValueError("Selecione ao menos um departamento para atualizar o catálogo.")

    limitador = LimitadorTaxa(max(0.5, float(limite_req_por_seg)))
    disjuntor = Disjuntor(ativo=True, limiar_falhas=4, espera_inicial_seg=5.0, espera_max_seg=30.0)
    atualizados = 0
    erros: List[Dict[str, Any]] = []
    turmas_salvas = 0
    cancelado = False

    def avisar(idx: int, depto_id: int, etapa: str) -> None:
        if on_progresso:
            try:
                on_progresso({
                    "atual": idx,
                    "total": len(lista_ids),
                    "departamento_id": depto_id,
                    "departamento_nome": nome_do_departamento(depto_id),
                    "etapa": etapa,
                    "turmas_salvas": turmas_salvas,
                    "erros": len(erros),
                })
            except Exception:
                pass

    async with SessaoPublicaSigaa(opcoes_cliente=opcoes_cliente) as sessao:
        for idx, dep_id in enumerate(lista_ids, start=1):
            if stop_event and stop_event.is_set():
                cancelado = True
                break
            avisar(idx, dep_id, "consultando")
            await disjuntor.liberar(0, lambda: bool(stop_event and stop_event.is_set()))
            if stop_event and stop_event.is_set():
                cancelado = True
                break
            await limitador.adquirir()
            await obter_limitador_global().adquirir(taxa_local=limite_req_por_seg)
            try:
                html = await sessao.consultar_turmas_departamento(dep_id, ano_n, per_n, nivel=nivel)
                disjuntor.registrar_sucesso()
                turmas = parse_turmas_publicas(
                    html,
                    departamento_id=dep_id,
                    departamento_nome=nome_do_departamento(dep_id),
                    periodo_padrao=periodo_str,
                )
                txt_norm = normalizar_texto(html)
                if turmas:
                    turmas_salvas += salvar_turmas(turmas, substituir_departamento=(dep_id, periodo_str))
                    atualizados += 1
                elif any(m in txt_norm for m in ("NAO FORAM ENCONTRADOS", "NENHUMA TURMA", "NENHUM REGISTRO ENCONTRADO")):
                    # Resposta válida confirmando 0 turmas: limpa registros obsoletos desse recorte!
                    limpar_departamento_periodo(dep_id, periodo_str)
                    atualizados += 1
                else:
                    erros.append({"departamento_id": dep_id, "erro": "Resposta inesperada sem tabela de turmas (cache anterior preservado)."})
            except Exception as e:
                disjuntor.registrar_falha()
                erros.append({"departamento_id": dep_id, "erro": f"{type(e).__name__}: {e}"})
            avisar(idx, dep_id, "concluido")

    return {
        "ok": atualizados > 0 and not cancelado,
        "cancelado": cancelado,
        "periodo": periodo_str,
        "departamentos_solicitados": len(lista_ids),
        "departamentos_atualizados": atualizados,
        "turmas_salvas": turmas_salvas,
        "erros": erros,
        "status": status_catalogo(),
    }


def popular_catalogo_demo(periodo: Optional[str] = None) -> Dict[str, Any]:
    """Popula o catálogo com turmas simuladas realistas da UnB para testes offline
    e Modo Demonstração (sem acessar a internet)."""
    per = periodo or semestres_referencia()["vigente"]
    amostra = [
        {"codigo": "CIC0004", "nome": "ALGORITMOS E PROGRAMAÇÃO DE COMPUTADORES", "turma": "01", "departamento_id": 508, "departamento_nome": "DEPTO CIÊNCIAS DA COMPUTAÇÃO - BRASÍLIA", "curso": "Ciência da Computação", "professor": "CARLA CASTANHO", "horario": "24M34 6M34", "campus": "Darcy Ribeiro", "local": "ICC Norte - LINF", "vagas_ofertadas": 40, "vagas_ocupadas": 38, "prerequisitos": "", "corequisitos": "", "creditos": 6, "carga_horaria": 90},
        {"codigo": "CIC0004", "nome": "ALGORITMOS E PROGRAMAÇÃO DE COMPUTADORES", "turma": "02", "departamento_id": 508, "departamento_nome": "DEPTO CIÊNCIAS DA COMPUTAÇÃO - BRASÍLIA", "curso": "Ciência da Computação", "professor": "VINICIUS RUELA", "horario": "35T23 6T23", "campus": "Darcy Ribeiro", "local": "PAT AT-012", "vagas_ofertadas": 40, "vagas_ocupadas": 40, "prerequisitos": "", "corequisitos": "", "creditos": 6, "carga_horaria": 90},
        {"codigo": "CIC0090", "nome": "ESTRUTURAS DE DADOS", "turma": "01", "departamento_id": 508, "departamento_nome": "DEPTO CIÊNCIAS DA COMPUTAÇÃO - BRASÍLIA", "curso": "Ciência da Computação", "professor": "EDUARDO ALCHIERI", "horario": "24M12", "campus": "Darcy Ribeiro", "local": "ICC Sul - Sala B1", "vagas_ofertadas": 45, "vagas_ocupadas": 42, "prerequisitos": "CIC0004", "corequisitos": "", "creditos": 4, "carga_horaria": 60},
        {"codigo": "CIC0090", "nome": "ESTRUTURAS DE DADOS", "turma": "02", "departamento_id": 508, "departamento_nome": "DEPTO CIÊNCIAS DA COMPUTAÇÃO - BRASÍLIA", "curso": "Ciência da Computação", "professor": "MARISTELA HOLANDA", "horario": "35M34", "campus": "Darcy Ribeiro", "local": "ICC Norte - Sala A2", "vagas_ofertadas": 45, "vagas_ocupadas": 45, "prerequisitos": "CIC0004", "corequisitos": "", "creditos": 4, "carga_horaria": 60},
        {"codigo": "CIC0097", "nome": "BANCOS DE DADOS", "turma": "01", "departamento_id": 508, "departamento_nome": "DEPTO CIÊNCIAS DA COMPUTAÇÃO - BRASÍLIA", "curso": "Ciência da Computação", "professor": "MARISTELA HOLANDA", "horario": "24T23", "campus": "Darcy Ribeiro", "local": "PAT AT-024", "vagas_ofertadas": 40, "vagas_ocupadas": 39, "prerequisitos": "CIC0090", "corequisitos": "", "creditos": 4, "carga_horaria": 60},
        {"codigo": "MAT0025", "nome": "CÁLCULO 1", "turma": "01", "departamento_id": 518, "departamento_nome": "DEPARTAMENTO DE MATEMÁTICA - BRASÍLIA", "curso": "Matemática / Engenharias", "professor": "RICARDO RUVIARO", "horario": "246M12", "campus": "Darcy Ribeiro", "local": "BSA Sul - Sala 101", "vagas_ofertadas": 60, "vagas_ocupadas": 55, "prerequisitos": "", "corequisitos": "", "creditos": 6, "carga_horaria": 90},
        {"codigo": "MAT0025", "nome": "CÁLCULO 1", "turma": "02", "departamento_id": 518, "departamento_nome": "DEPARTAMENTO DE MATEMÁTICA - BRASÍLIA", "curso": "Matemática / Engenharias", "professor": "LINEU NETO", "horario": "246T23", "campus": "Darcy Ribeiro", "local": "PJC BT-014", "vagas_ofertadas": 60, "vagas_ocupadas": 60, "prerequisitos": "", "corequisitos": "", "creditos": 6, "carga_horaria": 90},
        {"codigo": "MAT0026", "nome": "CÁLCULO 2", "turma": "01", "departamento_id": 518, "departamento_nome": "DEPARTAMENTO DE MATEMÁTICA - BRASÍLIA", "curso": "Matemática / Engenharias", "professor": "MAURO RINCON", "horario": "246M34", "campus": "Darcy Ribeiro", "local": "BSA Norte - Sala 202", "vagas_ofertadas": 55, "vagas_ocupadas": 52, "prerequisitos": "MAT0025", "corequisitos": "", "creditos": 6, "carga_horaria": 90},
        {"codigo": "MAT0031", "nome": "INTRODUÇÃO À ÁLGEBRA LINEAR", "turma": "01", "departamento_id": 518, "departamento_nome": "DEPARTAMENTO DE MATEMÁTICA - BRASÍLIA", "curso": "Matemática / Computação", "professor": "LUCAS MENDES", "horario": "35M12", "campus": "Darcy Ribeiro", "local": "BSA Sul - Sala 104", "vagas_ofertadas": 50, "vagas_ocupadas": 44, "prerequisitos": "", "corequisitos": "", "creditos": 4, "carga_horaria": 60},
        {"codigo": "FGA0158", "nome": "ORIENTAÇÃO POR OBJETOS", "turma": "01", "departamento_id": 673, "departamento_nome": "FACULDADE DE CIÊNCIAS E TECNOLOGIAS EM ENGENHARIA - BRASÍLIA", "curso": "Engenharia de Software", "professor": "ANDRE LUIZ PERON", "horario": "24T23", "campus": "Gama (FCTE/FGA)", "local": "UAC S1", "vagas_ofertadas": 45, "vagas_ocupadas": 43, "prerequisitos": "CIC0004", "corequisitos": "", "creditos": 4, "carga_horaria": 60},
        {"codigo": "FGA0158", "nome": "ORIENTAÇÃO POR OBJETOS", "turma": "02", "departamento_id": 673, "departamento_nome": "FACULDADE DE CIÊNCIAS E TECNOLOGIAS EM ENGENHARIA - BRASÍLIA", "curso": "Engenharia de Software", "professor": "MILENE SERRANO", "horario": "35M34", "campus": "Gama (FCTE/FGA)", "local": "UAC S2", "vagas_ofertadas": 45, "vagas_ocupadas": 45, "prerequisitos": "CIC0004", "corequisitos": "", "creditos": 4, "carga_horaria": 60},
        {"codigo": "FGA0211", "nome": "ESTRUTURAS DE DADOS 2", "turma": "01", "departamento_id": 673, "departamento_nome": "FACULDADE DE CIÊNCIAS E TECNOLOGIAS EM ENGENHARIA - BRASÍLIA", "curso": "Engenharia de Software", "professor": "MAURICIO SERRANO", "horario": "35T45", "campus": "Gama (FCTE/FGA)", "local": "UED Lab 2", "vagas_ofertadas": 40, "vagas_ocupadas": 38, "prerequisitos": "CIC0090 OU FGA0147", "corequisitos": "", "creditos": 4, "carga_horaria": 60},
        {"codigo": "FGA0242", "nome": "TÉCNICAS DE PROGRAMAÇÃO EM PLATAFORMAS EMERGENTES", "turma": "01", "departamento_id": 673, "departamento_nome": "FACULDADE DE CIÊNCIAS E TECNOLOGIAS EM ENGENHARIA - BRASÍLIA", "curso": "Engenharia de Software", "professor": "ANDRE LUIZ PERON", "horario": "24T45", "campus": "Gama (FCTE/FGA)", "local": "UAC S4", "vagas_ofertadas": 40, "vagas_ocupadas": 35, "prerequisitos": "FGA0158", "corequisitos": "", "creditos": 4, "carga_horaria": 60},
        {"codigo": "EST0023", "nome": "PROBABILIDADE E ESTATÍSTICA", "turma": "01", "departamento_id": 514, "departamento_nome": "DEPARTAMENTO DE ESTATÍSTICA - BRASÍLIA", "curso": "Estatística / Computação", "professor": "DONALD PIANTANIDA", "horario": "35T23", "campus": "Darcy Ribeiro", "local": "ICC Centro - Sala 12", "vagas_ofertadas": 50, "vagas_ocupadas": 47, "prerequisitos": "MAT0025", "corequisitos": "", "creditos": 4, "carga_horaria": 60},
        {"codigo": "ENE0068", "nome": "SISTEMAS DIGITAIS", "turma": "04", "departamento_id": 443, "departamento_nome": "DEPTO ENGENHARIA ELÉTRICA - BRASÍLIA", "curso": "Engenharia Elétrica", "professor": "DANIEL CAFÉ", "horario": "24T45", "campus": "Darcy Ribeiro", "local": "FT - Sala BT-08", "vagas_ofertadas": 35, "vagas_ocupadas": 33, "prerequisitos": "", "corequisitos": "ENE0069", "creditos": 4, "carga_horaria": 60},
        {"codigo": "ENE0069", "nome": "LABORATÓRIO DE SISTEMAS DIGITAIS", "turma": "01", "departamento_id": 443, "departamento_nome": "DEPTO ENGENHARIA ELÉTRICA - BRASÍLIA", "curso": "Engenharia Elétrica", "professor": "DANIEL CAFÉ", "horario": "6T45", "campus": "Darcy Ribeiro", "local": "FT - Lab Dig", "vagas_ofertadas": 20, "vagas_ocupadas": 18, "prerequisitos": "", "corequisitos": "ENE0068", "creditos": 2, "carga_horaria": 30},
    ]
    for item in amostra:
        item["periodo"] = per
        item["fonte"] = "demonstracao"
    qtd = salvar_turmas(amostra)
    return {"ok": True, "turmas_salvas": qtd, "periodo": per, "status": status_catalogo()}


def limpar_catalogo() -> None:
    with _lock:
        caminho = caminho_banco()
        _inicializados.pop(caminho, None)
        for arq in (caminho, caminho + "-wal", caminho + "-shm"):
            try:
                os.remove(arq)
            except FileNotFoundError:
                pass
