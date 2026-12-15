"""
Minha Matrícula — sincronização real, grade semanal e reconciliação (SIGAA Sniper 7.0.0).

Diferencia com clareza todos os estados acadêmicos:
  - confirmada     : matrícula real confirmada na última sincronização com o SIGAA;
  - planejada      : disciplina presente num plano do Planejador;
  - monitorada     : disciplina ativa no monitoramento do SIGAA Sniper;
  - pendente       : operação acadêmica registrada aguardando confirmação/execução;
  - desatualizada  : snapshot da matrícula excedeu o tempo de validade configurado;
  - incerta        : operação interrompida ou resposta ambígua aguardando conferência.

Regra fundamental: o sistema NUNCA interpreta uma disciplina planejada ou uma
resposta ambígua como matrícula efetivada.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

from bs4 import BeautifulSoup

from app.core.catalogo import semestres_referencia
from app.core.credentials import CredenciaisSigaa
from app.core.horarios import humano as horario_humano
from app.core.horarios import limpar_codigo_horario, montar_grade_semanal
from app.core.protecao import obter_limitador_global
from app.core.sigaa_session import SessaoAutenticadaSigaa
from app.utils.paths import pasta_data

ARQUIVO_MATRICULA = "minha_matricula.json"
ARQUIVO_MATRICULA_DEMO = "minha_matricula_demo.json"
TTL_DESATUALIZADA_HORAS = 24.0

ACAO_ATESTADO_MATRICULA = "menu_form_menu_discente_discente_menu:A]#{ portalDiscente.atestadoMatricula }"

_lock = threading.RLock()
_RE_CODIGO = re.compile(r"\b([A-Z]{2,6}\d{3,6})\b")


def hash_conta(usuario: str) -> str:
    """Identificador anônimo (SHA-256 truncado) da matrícula autenticada para
    evitar reutilização de snapshots ou operações entre contas diferentes."""
    norm = re.sub(r"\s+", "", str(usuario or "")).strip().lower()
    if not norm:
        return ""
    return hashlib.sha256(f"sniper-conta:{norm}".encode("utf-8")).hexdigest()[:16]


def _caminho_arquivo(demo: bool = False) -> str:
    return os.path.join(pasta_data(), ARQUIVO_MATRICULA_DEMO if demo else ARQUIVO_MATRICULA)


def parse_atestado_matricula(html: str, periodo_padrao: str = "") -> List[Dict[str, Any]]:
    """Extrai disciplinas efetivamente MATRICULADAS do HTML do Atestado de Matrícula."""
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    periodo = periodo_padrao or semestres_referencia()["vigente"]
    m_per = re.search(r"Per[ií]odo\s+Letivo[:\s]+(\d{4}\.\d)", html, re.I)
    if m_per:
        periodo = m_per.group(1)

    itens: List[Dict[str, Any]] = []
    vistos = set()

    for tr in soup.find_all("tr"):
        cols = [" ".join(td.get_text(" ", strip=True).split()) for td in tr.find_all(["td", "th"])]
        if len(cols) < 5:
            continue
        cod = cols[0].upper()
        if not re.fullmatch(r"[A-Z]{2,6}\d{3,6}", cod):
            continue
        status_raw = cols[3].upper()
        if "MATRICULAD" not in status_raw:
            continue
        if cod in vistos:
            continue
        vistos.add(cod)

        blob = cols[1]
        m_loc = re.search(r"Local:\s*(.+)$", blob, re.I)
        local = m_loc.group(1).strip() if m_loc else "A definir"
        sem_local = blob[:m_loc.start()].strip() if m_loc else blob
        partes_nome = re.split(r"\s+(?:Tipo:|Docente:|Professor:)", sem_local, maxsplit=1, flags=re.I)
        nome_prof = partes_nome[0].strip()
        m_prof = re.search(r"(?:Docente|Professor|Dr\.|Prof\.?)\s*:?\s*(.+)", sem_local, re.I)
        professor = m_prof.group(1).strip() if m_prof else ""
        nome = nome_prof

        turma_m = re.search(r"\d+", cols[2])
        turma = turma_m.group(0).zfill(2) if turma_m else cols[2].strip()
        hor_cod = limpar_codigo_horario(cols[4])
        ch = 60
        m_ch = re.search(r"(\d+)\s*h", blob, re.I)
        if m_ch:
            ch = int(m_ch.group(1))
        creditos = max(1, round(ch / 15))

        itens.append({
            "codigo": cod,
            "nome": nome or cod,
            "turma": turma,
            "professor": professor or "A consultar",
            "horario": hor_cod,
            "horario_humano": horario_humano(hor_cod),
            "local": local,
            "carga_horaria": ch,
            "creditos": creditos,
            "periodo": periodo,
            "status_sigaa": status_raw,
            "status": "confirmada",
        })
    return itens


def parse_turmas_portal(html: str, periodo_padrao: str = "") -> List[Dict[str, Any]]:
    """Fallback: extrai disciplinas matriculadas diretamente da tabela do Portal do Discente (`discente.jsf`)."""
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    periodo = periodo_padrao or semestres_referencia()["vigente"]
    itens: List[Dict[str, Any]] = []
    vistos = set()

    for tr in soup.find_all("tr"):
        txt = " ".join(tr.get_text(" ", strip=True).split())
        m_cod = _RE_CODIGO.search(txt)
        if not m_cod:
            continue
        tds = tr.find_all("td")
        if len(tds) < 3:
            continue
        # Exige sinal de turma virtual ou estrutura de tabela de turmas do semestre
        tem_form = tr.find("form", id=re.compile(r"form_acessarTurmaVirtual")) or tr.find("a", title=re.compile(r"Turma Virtual", re.I))
        if not tem_form:
            continue
        cod = m_cod.group(1).upper()
        if cod in vistos:
            continue
        vistos.add(cod)

        col0 = " ".join(tds[0].get_text(" ", strip=True).split())
        nome = col0.split(" - ", 1)[1].strip() if " - " in col0 else col0
        local = " ".join(tds[1].get_text(" ", strip=True).split()) if len(tds) > 1 else "A definir"
        hor = limpar_codigo_horario(" ".join(tds[2].get_text(" ", strip=True).split())) if len(tds) > 2 else ""
        m_turma = re.search(r"\bT(?:urma)?\s*0?(\d{1,2})\b", txt, re.I)
        turma = m_turma.group(1).zfill(2) if m_turma else "01"
        itens.append({
            "codigo": cod,
            "nome": nome or cod,
            "turma": turma,
            "professor": "A consultar",
            "horario": hor,
            "horario_humano": horario_humano(hor),
            "local": local or "A definir",
            "carga_horaria": 60,
            "creditos": 4,
            "periodo": periodo,
            "status_sigaa": "MATRICULADO",
            "status": "confirmada",
        })
    return itens


def _snapshot_vazio(sems: Dict[str, Any], conta_diferente: bool = False) -> Dict[str, Any]:
    return {
        "sincronizada": False,
        "simulada": False,
        "conta_hash": "",
        "conta_diferente": conta_diferente,
        "periodo": sems["vigente"],
        "sincronizado_em": None,
        "sincronizado_ts": None,
        "idade_horas": None,
        "desatualizada": True,
        "fonte": None,
        "disciplinas": [],
        "cumpridas": [],
        "carga_horaria_total": 0,
        "creditos_total": 0,
    }


def _ler_arquivo_snapshot(caminho: str) -> Optional[Dict[str, Any]]:
    if not os.path.isfile(caminho):
        return None
    try:
        with open(caminho, "r", encoding="utf-8") as f:
            dados = json.load(f)
        return dados if isinstance(dados, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def carregar_snapshot(
    ttl_horas: float = TTL_DESATUALIZADA_HORAS,
    apenas_real: bool = False,
    modo_demo: bool = False,
    conta_hash_esperada: str = "",
) -> Dict[str, Any]:
    """Lê o último snapshot persistido.

    Regras de isolamento (v7.1):
      - Dados de demonstração ficam em `minha_matricula_demo.json` e NUNCA
        sobrescrevem `minha_matricula.json` (real).
      - Com `apenas_real=True`, ignora totalmente qualquer snapshot demo.
      - Se `conta_hash_esperada` for informada e diferir da conta gravada no
        snapshot real, devolve snapshot vazio com `conta_diferente=True` para
        impedir reuso de dados de outro estudante.
    """
    sems = semestres_referencia()
    dados: Optional[Dict[str, Any]] = None
    eh_demo = False

    if modo_demo and not apenas_real:
        dados = _ler_arquivo_snapshot(_caminho_arquivo(demo=True))
        eh_demo = dados is not None
    else:
        dados = _ler_arquivo_snapshot(_caminho_arquivo(demo=False))
        if dados is not None and str(dados.get("fonte") or "") == "demonstracao":
            eh_demo = True
            if apenas_real:
                dados = None
        if dados is None and not apenas_real:
            dados_demo = _ler_arquivo_snapshot(_caminho_arquivo(demo=True))
            if dados_demo is not None:
                dados = dados_demo
                eh_demo = True

    if dados is None:
        return _snapshot_vazio(sems)

    conta_salva = str(dados.get("conta_hash") or "")
    if (not eh_demo) and conta_hash_esperada and conta_salva and conta_salva != conta_hash_esperada:
        return _snapshot_vazio(sems, conta_diferente=True)

    ts = dados.get("sincronizado_ts")
    idade_h = round((time.time() - float(ts)) / 3600.0, 2) if ts else None
    desat = (ts is None) or (idade_h is not None and idade_h > float(ttl_horas))
    discs = [dict(d) for d in (dados.get("disciplinas") or [])]
    for d in discs:
        if eh_demo:
            d["status"] = "simulada"
        else:
            d["status"] = "desatualizada" if desat else "confirmada"
    return {
        "sincronizada": bool(ts),
        "simulada": eh_demo,
        "conta_hash": conta_salva,
        "conta_diferente": False,
        "periodo": dados.get("periodo") or sems["vigente"],
        "sincronizado_em": dados.get("sincronizado_em"),
        "sincronizado_ts": ts,
        "idade_horas": idade_h,
        "desatualizada": desat,
        "fonte": dados.get("fonte"),
        "disciplinas": discs,
        "cumpridas": sorted({str(c).strip().upper() for c in (dados.get("cumpridas") or []) if str(c).strip()}),
        "carga_horaria_total": sum(int(d.get("carga_horaria") or 0) for d in discs),
        "creditos_total": sum(int(d.get("creditos") or 0) for d in discs),
    }


def salvar_snapshot(
    disciplinas: Sequence[Dict[str, Any]],
    periodo: str,
    fonte: str = "sigaa",
    cumpridas: Optional[Sequence[str]] = None,
    conta_hash: str = "",
) -> Dict[str, Any]:
    """Persiste snapshot validado com backup automático do anterior.
    Snapshots com `fonte='demonstracao'` são gravados em arquivo isolado e
    NUNCA sobrescrevem a matrícula real."""
    if not disciplinas:
        raise ValueError("Leitura vazia: o snapshot anterior foi preservado por segurança.")
    eh_demo = str(fonte or "").strip().lower() == "demonstracao"
    caminho = _caminho_arquivo(demo=eh_demo)
    agora = time.time()
    anterior = carregar_snapshot(apenas_real=not eh_demo, modo_demo=eh_demo)
    lista_cumpridas = (
        sorted({str(c).strip().upper() for c in cumpridas if str(c).strip()})
        if cumpridas is not None
        else anterior.get("cumpridas", [])
    )

    status_item = "simulada" if eh_demo else "confirmada"
    payload = {
        "periodo": periodo or semestres_referencia()["vigente"],
        "sincronizado_ts": agora,
        "sincronizado_em": datetime.fromtimestamp(agora).strftime("%d/%m/%Y %H:%M:%S"),
        "fonte": fonte,
        "simulada": eh_demo,
        "conta_hash": "" if eh_demo else str(conta_hash or anterior.get("conta_hash") or ""),
        "disciplinas": [dict(d, status=status_item) for d in disciplinas],
        "cumpridas": lista_cumpridas,
    }
    with _lock:
        if os.path.isfile(caminho):
            try:
                shutil.copy2(caminho, caminho + ".bak")
            except OSError:
                pass
        tmp = f"{caminho}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp, caminho)

    from app.core import auditoria
    auditoria.registrar("minha_matricula_sincronizada", detalhe=f"{len(disciplinas)} disciplina(s) ({fonte})")
    return carregar_snapshot(apenas_real=not eh_demo, modo_demo=eh_demo)


def salvar_cumpridas(codigos: Sequence[str], modo_demo: bool = False) -> Dict[str, Any]:
    """Atualiza lista local de disciplinas já cumpridas (para validação de pré-requisitos)."""
    caminho = _caminho_arquivo(demo=modo_demo)
    snap = carregar_snapshot(apenas_real=not modo_demo, modo_demo=modo_demo)
    novas = sorted({str(c).strip().upper() for c in codigos if re.fullmatch(r"[A-Z]{2,6}\d{3,6}", str(c).strip().upper())})
    payload = {
        "periodo": snap["periodo"],
        "sincronizado_ts": snap["sincronizado_ts"],
        "sincronizado_em": snap["sincronizado_em"],
        "fonte": snap["fonte"],
        "simulada": bool(modo_demo),
        "conta_hash": snap.get("conta_hash", ""),
        "disciplinas": snap["disciplinas"],
        "cumpridas": novas,
    }
    with _lock:
        tmp = f"{caminho}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp, caminho)
    return carregar_snapshot(apenas_real=not modo_demo, modo_demo=modo_demo)


def limpar_demo() -> None:
    """Remove o snapshot temporário de demonstração sem tocar na matrícula real."""
    caminho = _caminho_arquivo(demo=True)
    with _lock:
        for arq in (caminho, caminho + ".bak"):
            try:
                os.remove(arq)
            except FileNotFoundError:
                pass


async def sincronizar_com_sigaa(
    credenciais: CredenciaisSigaa,
    urls: Optional[Dict[str, str]] = None,
    opcoes_cliente: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Sincroniza matrículas reais do estudante diretamente via HTTPX (sem navegador)."""
    await obter_limitador_global().adquirir()
    async with SessaoAutenticadaSigaa(credenciais, urls=urls, opcoes_cliente=opcoes_cliente) as sessao:
        ok, msg = await sessao.login()
        if not ok:
            raise RuntimeError(msg)

        periodo = semestres_referencia()["vigente"]
        disciplinas: List[Dict[str, Any]] = []
        fonte = "sigaa_atestado"

        try:
            await obter_limitador_global().adquirir()
            resp = await sessao.acionar_menu_discente(ACAO_ATESTADO_MATRICULA)
            disciplinas = parse_atestado_matricula(resp.text, periodo_padrao=periodo)
        except Exception:
            disciplinas = []

        if not disciplinas:
            fonte = "sigaa_portal"
            disciplinas = parse_turmas_portal(sessao.ultimo_portal_html, periodo_padrao=periodo)

        if not disciplinas:
            raise RuntimeError(
                "Não foi possível confirmar disciplinas matriculadas no SIGAA (atestado e portal sem linhas reconhecíveis). "
                "Os dados anteriores foram preservados."
            )

        snap = salvar_snapshot(
            disciplinas,
            periodo=disciplinas[0].get("periodo") or periodo,
            fonte=fonte,
            conta_hash=hash_conta(credenciais.usuario),
        )
        return {"ok": True, "snapshot": snap, "quantidade": len(disciplinas), "fonte": fonte}


def sincronizar_demo(periodo: Optional[str] = None) -> Dict[str, Any]:
    """Carrega matrícula fictícia para demonstração/testes em arquivo isolado
    (`minha_matricula_demo.json`), sem sobrescrever a matrícula real."""
    per = periodo or semestres_referencia()["vigente"]
    demo_discs = [
        {
            "codigo": "CIC0090", "nome": "ESTRUTURAS DE DADOS", "turma": "01",
            "professor": "EDUARDO ALCHIERI", "horario": "24M12",
            "horario_humano": horario_humano("24M12"), "local": "ICC Sul - Sala B1",
            "carga_horaria": 60, "creditos": 4, "periodo": per,
            "status_sigaa": "MATRICULADO (DEMO)", "status": "simulada",
        },
        {
            "codigo": "MAT0031", "nome": "INTRODUÇÃO À ÁLGEBRA LINEAR", "turma": "01",
            "professor": "LUCAS MENDES", "horario": "35M12",
            "horario_humano": horario_humano("35M12"), "local": "BSA Sul - Sala 104",
            "carga_horaria": 60, "creditos": 4, "periodo": per,
            "status_sigaa": "MATRICULADO (DEMO)", "status": "simulada",
        },
        {
            "codigo": "FGA0158", "nome": "ORIENTAÇÃO POR OBJETOS", "turma": "01",
            "professor": "ANDRE LUIZ PERON", "horario": "24T23",
            "horario_humano": horario_humano("24T23"), "local": "UAC S1",
            "carga_horaria": 60, "creditos": 4, "periodo": per,
            "status_sigaa": "MATRICULADO (DEMO)", "status": "simulada",
        },
    ]
    snap = salvar_snapshot(
        demo_discs,
        periodo=per,
        fonte="demonstracao",
        cumpridas=["CIC0004", "MAT0025"],
    )
    return {"ok": True, "snapshot": snap, "quantidade": len(demo_discs), "fonte": "demonstracao", "simulada": True}


def visao_consolidada(
    disciplinas_monitoradas: Sequence[Any] = (),
    disciplinas_planejadas: Sequence[Dict[str, Any]] = (),
    operacoes_academicas: Sequence[Dict[str, Any]] = (),
    ttl_horas: float = TTL_DESATUALIZADA_HORAS,
    modo_demo: bool = False,
    conta_hash_esperada: str = "",
) -> Dict[str, Any]:
    """Consolida matrícula confirmada, monitoradas, planejadas e operações com
    clara distinção de status + grade semanal + conflitos."""
    snap = carregar_snapshot(ttl_horas=ttl_horas, modo_demo=modo_demo, conta_hash_esperada=conta_hash_esperada)
    itens_grade: List[Dict[str, Any]] = []

    for d in snap["disciplinas"]:
        itens_grade.append(dict(d))

    codigos_confirmados = {d["codigo"] for d in snap["disciplinas"]}
    sobreposicoes_codigo: List[Dict[str, Any]] = []

    monitoradas_fmt: List[Dict[str, Any]] = []
    for m in disciplinas_monitoradas:
        cod = getattr(m, "codigo", None) or (m.get("codigo") if isinstance(m, dict) else "")
        turma = getattr(m, "turma", None) or (m.get("turma") if isinstance(m, dict) else "")
        ativa = getattr(m, "ativa", True) if not isinstance(m, dict) else bool(m.get("ativa", True))
        hor = getattr(m, "horario", "") if not isinstance(m, dict) else str(m.get("horario") or "")
        nome = getattr(m, "nome", "") if not isinstance(m, dict) else str(m.get("nome") or "")
        prof = getattr(m, "professor", "") if not isinstance(m, dict) else str(m.get("professor") or "")
        local = getattr(m, "local", "") if not isinstance(m, dict) else str(m.get("local") or "")
        if not cod:
            continue
        item_m = {
            "codigo": cod.upper(),
            "turma": str(turma),
            "nome": nome or cod.upper(),
            "professor": prof,
            "horario": hor,
            "horario_humano": horario_humano(hor) if hor else "",
            "local": local,
            "ativa": ativa,
            "status": "monitorada",
            "ja_matriculada": cod.upper() in codigos_confirmados,
        }
        monitoradas_fmt.append(item_m)
        if ativa and cod.upper() in codigos_confirmados:
            sobreposicoes_codigo.append({
                "codigo": cod.upper(),
                "turma": str(turma),
                "aviso": f"{cod.upper()}-{turma} está no monitoramento, mas você já consta matriculado em {cod.upper()}.",
            })
        if ativa and hor:
            itens_grade.append(item_m)

    planejadas_fmt: List[Dict[str, Any]] = []
    for p in disciplinas_planejadas:
        item_p = {**p, "status": "planejada"}
        planejadas_fmt.append(item_p)
        if p.get("horario"):
            itens_grade.append(item_p)

    pendentes = [op for op in operacoes_academicas if op.get("estado") in (
        "rascunho", "planejada", "aguardando_disponibilidade", "aguardando_validacao",
        "aguardando_confirmacao", "retirada_autorizada", "retirada_em_andamento",
        "retirada_confirmada", "destino_pendente", "destino_em_andamento", "em_execucao",
    )]
    incertas = [op for op in operacoes_academicas if op.get("estado") in ("incerta", "conferencia_manual", "parcialmente_concluida")]

    grade = montar_grade_semanal(itens_grade)
    grade_confirmada = montar_grade_semanal(snap["disciplinas"])

    return {
        "snapshot": snap,
        "grade_confirmada": grade_confirmada,
        "grade_completa": grade,
        "monitoradas": monitoradas_fmt,
        "planejadas": planejadas_fmt,
        "sobreposicoes_codigo": sobreposicoes_codigo,
        "operacoes_pendentes": pendentes,
        "operacoes_incertas": incertas,
        "legenda_estados": {
            "confirmada": "Matrícula real confirmada no SIGAA",
            "planejada": "Disciplina planejada (ainda não matriculada)",
            "monitorada": "Disciplina monitorada pelo SIGAA Sniper",
            "pendente": "Solicitação acadêmica pendente ou em andamento",
            "desatualizada": "Informação do SIGAA desatualizada — sincronize novamente",
            "incerta": "Resultado incerto ou parcial — confira no SIGAA antes de repetir",
            "simulada": "Dados de demonstração (fictícios — nunca autorizam operação real)",
        },
    }
