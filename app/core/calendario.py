"""
Calendário acadêmico e períodos de matrícula da UnB (SIGAA Sniper 7.0.0).

Mantém datas conhecidas da UnB (2025.4 a 2027.2), permite consulta controlada
à página pública da SAA (`https://saa.unb.br/calendario-academico-graduacao/`)
para detectar novas versões de calendários oficiais, exige revisão/confirmação
manual (`conferido=True`) e exporta para `.ics` (RFC 5545).

Regra fundamental de segurança (seção 11):
  - Datas extraídas automaticamente NUNCA habilitam sozinhas operações
    irreversíveis (retirada, troca, trancamento). Exigem revisão manual e
    validação da disponibilidade real no SIGAA.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx

from app.core.catalogo import semestres_referencia
from app.core.horarios import intervalos_por_dia, para_mascara
from app.utils.paths import pasta_data

ARQUIVO_CALENDARIO = "calendario.json"
URL_SAA_CALENDARIO = "https://saa.unb.br/calendario-academico-graduacao/"

_lock = threading.RLock()

ROTULOS_JANELAS = {
    "matricula_regular": "Matrícula Regular",
    "resultado_matricula": "Resultado da Matrícula",
    "rematricula": "Rematrícula",
    "resultado_rematricula": "Resultado da Rematrícula",
    "matricula_extraordinaria": "Matrícula Extraordinária",
    "retirada": "Retirada de Disciplina",
    "trancamento_parcial": "Trancamento Parcial Automático",
    "trancamento_geral": "Trancamento Geral Automático",
    "aulas": "Período Letivo (Aulas)",
}

# Base de referência da UnB (derivada dos calendários oficiais públicos da SAA/UnB).
# Marcada inicialmente como referência local (`conferido: False`) até revisão do estudante.
CALENDARIOS_BASE: Dict[str, Dict[str, Any]] = {
    "2026.1": {
        "periodo": "2026.1",
        "fonte": "Referência SAA/UnB (embutida)",
        "conferido": False,
        "janelas": [
            {"tipo": "matricula_regular", "inicio": "2026-02-23T07:00", "fim": "2026-03-01T23:59"},
            {"tipo": "resultado_matricula", "inicio": "2026-03-06T18:00", "fim": "2026-03-06T23:59"},
            {"tipo": "rematricula", "inicio": "2026-03-09T07:00", "fim": "2026-03-11T23:59"},
            {"tipo": "resultado_rematricula", "inicio": "2026-03-13T18:00", "fim": "2026-03-13T23:59"},
            {"tipo": "aulas", "inicio": "2026-03-16T08:00", "fim": "2026-07-11T22:30"},
            {"tipo": "matricula_extraordinaria", "inicio": "2026-03-16T10:00", "fim": "2026-03-20T23:59"},
            {"tipo": "retirada", "inicio": "2026-03-16T07:00", "fim": "2026-03-27T23:59"},
            {"tipo": "trancamento_parcial", "inicio": "2026-03-28T00:00", "fim": "2026-05-15T23:59"},
        ],
    },
    "2026.2": {
        "periodo": "2026.2",
        "fonte": "Referência SAA/UnB (embutida)",
        "conferido": False,
        "janelas": [
            {"tipo": "matricula_regular", "inicio": "2026-07-20T07:00", "fim": "2026-07-26T23:59"},
            {"tipo": "resultado_matricula", "inicio": "2026-07-31T18:00", "fim": "2026-07-31T23:59"},
            {"tipo": "rematricula", "inicio": "2026-08-03T07:00", "fim": "2026-08-05T23:59"},
            {"tipo": "resultado_rematricula", "inicio": "2026-08-07T18:00", "fim": "2026-08-07T23:59"},
            {"tipo": "aulas", "inicio": "2026-08-10T08:00", "fim": "2026-12-14T22:30"},
            {"tipo": "matricula_extraordinaria", "inicio": "2026-08-10T10:00", "fim": "2026-08-14T23:59"},
            {"tipo": "retirada", "inicio": "2026-08-10T07:00", "fim": "2026-08-21T23:59"},
            {"tipo": "trancamento_parcial", "inicio": "2026-08-22T00:00", "fim": "2026-10-16T23:59"},
        ],
    },
    "2027.1": {
        "periodo": "2027.1",
        "fonte": "Referência SAA/UnB (embutida)",
        "conferido": False,
        "janelas": [
            {"tipo": "matricula_regular", "inicio": "2027-02-24T07:00", "fim": "2027-03-01T23:59"},
            {"tipo": "resultado_matricula", "inicio": "2027-03-05T18:00", "fim": "2027-03-05T23:59"},
            {"tipo": "rematricula", "inicio": "2027-03-08T07:00", "fim": "2027-03-10T23:59"},
            {"tipo": "resultado_rematricula", "inicio": "2027-03-12T18:00", "fim": "2027-03-12T23:59"},
            {"tipo": "aulas", "inicio": "2027-03-15T08:00", "fim": "2027-07-10T22:30"},
            {"tipo": "matricula_extraordinaria", "inicio": "2027-03-15T10:00", "fim": "2027-03-19T23:59"},
            {"tipo": "retirada", "inicio": "2027-03-15T07:00", "fim": "2027-03-26T23:59"},
            {"tipo": "trancamento_parcial", "inicio": "2027-03-27T00:00", "fim": "2027-05-14T23:59"},
        ],
    },
}

_RE_PDF_SAA = re.compile(
    r'https://saa\.unb\.br/wp-content/uploads/[^"\'\s<>]+?/'
    r'((\d{4})_(\d)_Calend_(Mat|Matricula|Ativ|Atv)_Grad_'
    r'(\d{2})_(\d{2})_(\d{2,4})(?:_v(\d+))?\.pdf)',
    re.IGNORECASE,
)

_RE_INTERVALO_AULAS = re.compile(
    r"(\d{4}\.[124])\s*[:\-–]\s*(\d{2}/\d{2})(?:/\d{2,4})?\s*(?:a|até)\s*(\d{2}/\d{2}/\d{4})",
    re.IGNORECASE,
)


def _caminho() -> str:
    return os.path.join(pasta_data(), ARQUIVO_CALENDARIO)


def _salvar_estado(dados: Dict[str, Any]) -> None:
    caminho = _caminho()
    with _lock:
        tmp = f"{caminho}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=2)
        os.replace(tmp, caminho)


def carregar_calendario() -> Dict[str, Any]:
    caminho = _caminho()
    base = {
        "versao": 1,
        "ultima_consulta_saa": None,
        "ultima_consulta_saa_ts": None,
        "pdfs_detectados": {},
        "mudancas_nao_lidas": [],
        "periodos": copy.deepcopy(CALENDARIOS_BASE),
    }
    if not os.path.isfile(caminho):
        return base
    try:
        with open(caminho, "r", encoding="utf-8") as f:
            salvo = json.load(f)
        if not isinstance(salvo, dict):
            return base
    except (OSError, json.JSONDecodeError):
        return base

    periodos = copy.deepcopy(CALENDARIOS_BASE)
    for per, info in (salvo.get("periodos") or {}).items():
        if isinstance(info, dict):
            periodos[per] = info
    return {
        "versao": 1,
        "ultima_consulta_saa": salvo.get("ultima_consulta_saa"),
        "ultima_consulta_saa_ts": salvo.get("ultima_consulta_saa_ts"),
        "pdfs_detectados": dict(salvo.get("pdfs_detectados") or {}),
        "mudancas_nao_lidas": list(salvo.get("mudancas_nao_lidas") or []),
        "periodos": periodos,
    }


MESES_PT = [
    "", "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]


def _formatar_hora_br(dt: datetime) -> str:
    if dt.minute == 0:
        return f"{dt.hour}h"
    return f"{dt.hour:02d}h{dt.minute:02d}"


def formatar_data_br(valor: Optional[str], incluir_hora: bool = True) -> str:
    """Formata data ISO em português brasileiro legível (`15/03/2027` ou `15/03/2027 às 10h`).
    Nunca inventa horário quando a string original contém apenas data (`YYYY-MM-DD`)."""
    if not valor:
        return "—"
    bruto = str(valor).strip()
    tem_hora = ("T" in bruto or " " in bruto) and (":" in bruto)
    dt = _parse_iso(bruto)
    if not dt:
        return bruto
    data_txt = dt.strftime("%d/%m/%Y")
    if not incluir_hora or not tem_hora:
        return data_txt
    if dt.hour == 0 and dt.minute == 0:
        return data_txt
    return f"{data_txt} às {_formatar_hora_br(dt)}"


def formatar_intervalo_br(inicio: Optional[str], fim: Optional[str]) -> str:
    """Formata intervalo acadêmico em português natural:
      - Mesmo dia sem horário: `06/03/2026`
      - Mesmo dia com horário: `06/03/2026, 18h — 23h59`
      - Mesmo mês/ano: `15/03, 10h — 19/03/2027, 23h59` (ou `15 a 19 de março de 2027`)
      - Meses diferentes: `15/03/2027 — 10/07/2027`
    """
    dt_i, dt_f = _parse_iso(inicio), _parse_iso(fim)
    if not dt_i or not dt_f:
        return f"{formatar_data_br(inicio)} — {formatar_data_br(fim)}"
    tem_h_i = ("T" in str(inicio) or ":" in str(inicio)) and not (dt_i.hour == 0 and dt_i.minute == 0)
    tem_h_f = ("T" in str(fim) or ":" in str(fim)) and not (dt_f.hour == 23 and dt_f.minute == 59 and not tem_h_i)

    if dt_i.date() == dt_f.date():
        if tem_h_i:
            return f"{dt_i.strftime('%d/%m/%Y')}, {_formatar_hora_br(dt_i)} — {_formatar_hora_br(dt_f)}"
        return dt_i.strftime("%d/%m/%Y")

    if dt_i.year == dt_f.year and dt_i.month == dt_f.month and not tem_h_i:
        return f"{dt_i.day} a {dt_f.day} de {MESES_PT[dt_i.month]} de {dt_i.year}"

    if dt_i.year == dt_f.year:
        p1 = f"{dt_i.strftime('%d/%m')}, {_formatar_hora_br(dt_i)}" if tem_h_i else dt_i.strftime("%d/%m")
        p2 = f"{dt_f.strftime('%d/%m/%Y')}, {_formatar_hora_br(dt_f)}" if tem_h_f else dt_f.strftime("%d/%m/%Y")
        return f"{p1} — {p2}"

    p1 = formatar_data_br(inicio, incluir_hora=tem_h_i)
    p2 = formatar_data_br(fim, incluir_hora=tem_h_f)
    return f"{p1} — {p2}"


def _parse_iso(valor: Optional[str]) -> Optional[datetime]:
    if not valor:
        return None
    try:
        return datetime.fromisoformat(str(valor))
    except ValueError:
        return None


def extrair_documentos_saa(html: str) -> Dict[str, Any]:
    """Lê links de PDFs oficiais e intervalos letivos publicados na página da SAA/UnB."""
    pdfs: Dict[str, Dict[str, Any]] = {}
    for m in _RE_PDF_SAA.finditer(html or ""):
        nome, ano, sem, tipo, dd, mm, aa, rev = m.groups()
        ano_doc = int(aa) + (2000 if len(aa) == 2 else 0)
        try:
            dt_doc = date(ano_doc, int(mm), int(dd))
        except ValueError:
            continue
        tipo_norm = "matricula" if tipo.lower().startswith("mat") else "atividades"
        chave = f"{ano}.{sem}:{tipo_norm}"
        ord_key = (dt_doc.toordinal(), int(rev or 0))
        item = {
            "periodo": f"{ano}.{sem}",
            "tipo": tipo_norm,
            "nome": nome,
            "url": m.group(0),
            "versao": dt_doc.isoformat() + (f"v{rev}" if rev else ""),
            "_ord": ord_key,
        }
        if chave not in pdfs or ord_key > pdfs[chave]["_ord"]:
            pdfs[chave] = item
    for v in pdfs.values():
        v.pop("_ord", None)

    periodos_aulas: Dict[str, Dict[str, str]] = {}
    for m in _RE_INTERVALO_AULAS.finditer(html or ""):
        per, ini_dm, fim_dmy = m.groups()
        try:
            fim_dt = datetime.strptime(fim_dmy, "%d/%m/%Y")
            ini_d, ini_m = (int(x) for x in ini_dm.split("/"))
            ini_dt = datetime(fim_dt.year, ini_m, ini_d, 8, 0)
            if ini_dt > fim_dt:
                ini_dt = datetime(fim_dt.year - 1, ini_m, ini_d, 8, 0)
            periodos_aulas[per] = {
                "inicio": ini_dt.isoformat(timespec="minutes"),
                "fim": fim_dt.replace(hour=22, minute=30).isoformat(timespec="minutes"),
            }
        except ValueError:
            continue

    return {"pdfs": pdfs, "periodos_aulas": periodos_aulas}


def atualizar_calendario_saa(cliente: Any = None) -> Dict[str, Any]:
    """Consulta a página pública da SAA/UnB (sem login) para detectar novas versões
    de calendários oficiais e atualiza o cache local mantendo `conferido=False`."""
    proprio = cliente is None
    cli = cliente or httpx.Client(
        timeout=15.0,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0 (SIGAA Sniper - Calendario SAA UnB)"},
    )
    try:
        resp = cli.get(URL_SAA_CALENDARIO)
    except httpx.HTTPError as e:
        raise ValueError(f"Não foi possível consultar a página da SAA/UnB ({type(e).__name__}).")
    finally:
        if proprio:
            cli.close()
    if resp.status_code != 200:
        raise ValueError(f"A página da SAA/UnB respondeu HTTP {resp.status_code}.")

    extraido = extrair_documentos_saa(resp.text)
    estado = carregar_calendario()
    antigos = estado.get("pdfs_detectados") or {}
    novos = extraido["pdfs"]
    mudancas: List[Dict[str, Any]] = []

    for chave, info in novos.items():
        prev = antigos.get(chave)
        if not prev:
            mudancas.append({"tipo": "novo_documento", "chave": chave, "periodo": info["periodo"], "versao": info["versao"], "nome": info["nome"]})
        elif prev.get("versao") != info["versao"] or prev.get("url") != info["url"]:
            mudancas.append({"tipo": "versao_atualizada", "chave": chave, "periodo": info["periodo"], "de": prev.get("versao"), "para": info["versao"], "nome": info["nome"]})
            per_obj = estado["periodos"].get(info["periodo"])
            if per_obj:
                per_obj["conferido"] = False  # nova versão exige nova revisão manual!

    for per, intervalo in extraido["periodos_aulas"].items():
        per_obj = estado["periodos"].setdefault(per, {
            "periodo": per,
            "fonte": URL_SAA_CALENDARIO,
            "conferido": False,
            "janelas": [],
        })
        janelas = per_obj.setdefault("janelas", [])
        aulas_j = next((j for j in janelas if j.get("tipo") == "aulas"), None)
        if aulas_j is None:
            janelas.append({"tipo": "aulas", **intervalo})
            per_obj["conferido"] = False
        elif aulas_j.get("inicio") != intervalo["inicio"] or aulas_j.get("fim") != intervalo["fim"]:
            aulas_j.update(intervalo)
            per_obj["conferido"] = False
            mudancas.append({"tipo": "aulas_alteradas", "periodo": per, **intervalo})

    agora = time.time()
    estado["ultima_consulta_saa_ts"] = agora
    estado["ultima_consulta_saa"] = datetime.fromtimestamp(agora).strftime("%d/%m/%Y %H:%M")
    estado["pdfs_detectados"] = novos
    if mudancas:
        estado["mudancas_nao_lidas"] = (estado.get("mudancas_nao_lidas") or [])[-20:] + mudancas
    _salvar_estado(estado)

    from app.core import auditoria
    auditoria.registrar("calendario_saa_consultado", detalhe=f"{len(novos)} documento(s), {len(mudancas)} mudança(s)")
    return {"ok": True, "documentos": len(novos), "mudancas": mudancas, "estado": resumo_calendario()}


def confirmar_revisao_calendario(periodo: str, janelas: Optional[Sequence[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Registra revisão manual (e eventuais correções) do usuário para um semestre."""
    estado = carregar_calendario()
    per_obj = estado["periodos"].get(periodo)
    if not per_obj:
        per_obj = {"periodo": periodo, "fonte": "Revisão manual do usuário", "janelas": []}
        estado["periodos"][periodo] = per_obj
    if janelas is not None:
        validadas = []
        for j in janelas:
            tipo = str(j.get("tipo") or "").strip()
            ini = str(j.get("inicio") or "").strip()
            fim = str(j.get("fim") or "").strip()
            if not tipo or not ini or not fim:
                continue
            dt_i, dt_f = _parse_iso(ini), _parse_iso(fim)
            if not dt_i or not dt_f or dt_i > dt_f:
                raise ValueError(f"Janela '{tipo}' com datas inválidas ({ini} → {fim}).")
            validadas.append({"tipo": tipo, "inicio": dt_i.isoformat(timespec="minutes"), "fim": dt_f.isoformat(timespec="minutes")})
        per_obj["janelas"] = sorted(validadas, key=lambda x: (x["inicio"], x["tipo"]))
        per_obj["fonte"] = "Revisado manualmente pelo usuário"
    per_obj["conferido"] = True
    per_obj["conferido_em"] = datetime.now().strftime("%d/%m/%Y %H:%M")
    estado["mudancas_nao_lidas"] = [m for m in (estado.get("mudancas_nao_lidas") or []) if m.get("periodo") != periodo]
    _salvar_estado(estado)
    from app.core import auditoria
    auditoria.registrar("calendario_confirmado", detalhe=periodo)
    return resumo_calendario()


def verificar_janela_operacao(tipo_janela: str, periodo: Optional[str] = None, agora: Optional[datetime] = None) -> Dict[str, Any]:
    """Verifica se uma janela (ex: `retirada`, `trancamento_parcial`, `matricula_extraordinaria`)
    consta aberta no calendário e se foi revisada manualmente."""
    dt_agora = agora or datetime.now()
    estado = carregar_calendario()
    per = periodo or semestres_referencia(dt_agora.date())["vigente"]
    per_obj = estado["periodos"].get(per)
    if not per_obj:
        return {"periodo": per, "tipo": tipo_janela, "encontrada": False, "aberta": False, "conferido": False,
                "aviso": f"Calendário do semestre {per} não encontrado localmente."}
    j = next((x for x in (per_obj.get("janelas") or []) if x.get("tipo") == tipo_janela), None)
    if not j:
        return {"periodo": per, "tipo": tipo_janela, "encontrada": False, "aberta": False, "conferido": bool(per_obj.get("conferido")),
                "aviso": f"Período de {ROTULOS_JANELAS.get(tipo_janela, tipo_janela)} não cadastrado para {per}."}
    dt_i, dt_f = _parse_iso(j.get("inicio")), _parse_iso(j.get("fim"))
    aberta = bool(dt_i and dt_f and dt_i <= dt_agora <= dt_f)
    conferido = bool(per_obj.get("conferido"))
    aviso = ""
    if not conferido:
        aviso = "Datas ainda não revisadas manualmente — confirme no calendário oficial da SAA e no SIGAA."
    elif not aberta:
        aviso = f"Fora da janela cadastrada ({formatar_intervalo_br(j.get('inicio'), j.get('fim'))})."
    return {
        "periodo": per,
        "tipo": tipo_janela,
        "rotulo": ROTULOS_JANELAS.get(tipo_janela, tipo_janela),
        "encontrada": True,
        "inicio": j.get("inicio"),
        "fim": j.get("fim"),
        "intervalo_br": formatar_intervalo_br(j.get("inicio"), j.get("fim")),
        "aberta": aberta,
        "conferido": conferido,
        "aviso": aviso,
    }


def _comparar_periodo(per: str) -> Tuple[int, int]:
    try:
        a, s = str(per).split(".", 1)
        return int(a), int(s)
    except ValueError:
        return (0, 0)


def resumo_calendario(agora: Optional[datetime] = None) -> Dict[str, Any]:
    dt_agora = agora or datetime.now()
    sems = semestres_referencia(dt_agora.date())
    estado = carregar_calendario()
    ativas: List[Dict[str, Any]] = []
    proximas: List[Dict[str, Any]] = []
    chave_vig = _comparar_periodo(sems["vigente"])

    periodos_enriquecidos: Dict[str, Any] = {}
    for per, per_obj in sorted(estado["periodos"].items()):
        janelas_fmt = []
        conferido = bool(per_obj.get("conferido"))
        fonte_txt = str(per_obj.get("fonte") or URL_SAA_CALENDARIO)
        if conferido:
            procedencia = "revisao_manual"
            procedencia_rotulo = "Confirmado manualmente"
        elif "saa.unb.br" in fonte_txt.lower():
            procedencia = "parcial_saa"
            procedencia_rotulo = "Detectado na SAA (não conferido)"
        else:
            procedencia = "referencia_embutida"
            procedencia_rotulo = "Referência local (não conferida)"

        for j in per_obj.get("janelas") or []:
            dt_i, dt_f = _parse_iso(j.get("inicio")), _parse_iso(j.get("fim"))
            if not dt_i or not dt_f:
                continue
            if dt_i <= dt_agora <= dt_f:
                situacao = "em_andamento"
                dias_rest = max(0, (dt_f.date() - dt_agora.date()).days)
            elif dt_i > dt_agora:
                situacao = "futuro"
                dias_rest = max(0, (dt_i.date() - dt_agora.date()).days)
            else:
                situacao = "encerrado"
                dias_rest = 0

            item = {
                "periodo": per,
                "tipo": j["tipo"],
                "rotulo": ROTULOS_JANELAS.get(j["tipo"], j["tipo"]),
                "inicio": j["inicio"],
                "fim": j["fim"],
                "inicio_br": formatar_data_br(j["inicio"]),
                "fim_br": formatar_data_br(j["fim"]),
                "intervalo_br": formatar_intervalo_br(j["inicio"], j["fim"]),
                "situacao": situacao,
                "dias_restantes": dias_rest,
                "conferido": conferido,
                "procedencia": procedencia,
                "procedencia_rotulo": procedencia_rotulo,
            }
            janelas_fmt.append(item)
            if situacao == "em_andamento":
                ativas.append(item)
            elif situacao == "futuro":
                proximas.append(item)

        periodos_enriquecidos[per] = {
            **per_obj,
            "procedencia": procedencia,
            "procedencia_rotulo": procedencia_rotulo,
            "semestre_passado": _comparar_periodo(per) < chave_vig,
            "eh_vigente": per == sems["vigente"],
            "eh_proximo": per == sems["proximo"],
            "janelas": janelas_fmt,
        }

    proximas.sort(key=lambda x: x["inicio"])
    return {
        "semestre_vigente": sems["vigente"],
        "proximo_semestre": sems["proximo"],
        "ultima_consulta_saa": estado.get("ultima_consulta_saa"),
        "fonte_oficial": URL_SAA_CALENDARIO,
        "fuso": "Horário de Brasília (BRT, UTC-3)",
        "pdfs_detectados": list((estado.get("pdfs_detectados") or {}).values()),
        "mudancas_nao_lidas": estado.get("mudancas_nao_lidas") or [],
        "janelas_ativas": ativas,
        "proximas_janelas": proximas[:8],
        "periodos": periodos_enriquecidos,
        "rotulos": dict(ROTULOS_JANELAS),
    }


def exportar_ics(periodo: Optional[str] = None) -> str:
    """Gera arquivo iCalendar (.ics — RFC 5545) com os prazos do semestre."""
    estado = carregar_calendario()
    alvo_periodos = [periodo] if periodo and periodo in estado["periodos"] else sorted(estado["periodos"].keys())
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    linhas = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//SIGAA Sniper//Calendario Academico UnB//PT-BR",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for per in alvo_periodos:
        per_obj = estado["periodos"].get(per) or {}
        for j in per_obj.get("janelas") or []:
            dt_i, dt_f = _parse_iso(j.get("inicio")), _parse_iso(j.get("fim"))
            if not dt_i or not dt_f:
                continue
            uid_hash = hashlib.sha1(f"{per}-{j['tipo']}-{j['inicio']}".encode("utf-8")).hexdigest()[:16]
            rotulo = ROTULOS_JANELAS.get(j["tipo"], j["tipo"])
            conferido_txt = "Revisado manualmente" if per_obj.get("conferido") else "Referencia nao conferida"
            linhas.extend([
                "BEGIN:VEVENT",
                f"UID:sigaa-sniper-{uid_hash}@unb.local",
                f"DTSTAMP:{stamp}",
                f"DTSTART:{dt_i.strftime('%Y%m%dT%H%M%S')}",
                f"DTEND:{dt_f.strftime('%Y%m%dT%H%M%S')}",
                f"SUMMARY:[UnB {per}] {rotulo}",
                f"DESCRIPTION:Calendario Academico UnB {per} - {rotulo} ({conferido_txt}). Fonte: {per_obj.get('fonte', URL_SAA_CALENDARIO)}",
                "END:VEVENT",
            ])
    linhas.append("END:VCALENDAR")
    return "\r\n".join(linhas) + "\r\n"


def _texto_ics(texto: Any) -> str:
    return re.sub(r"([\\;,])", r"\\\1", str(texto or "")).replace("\r", "").replace("\n", "\\n")


def exportar_grade_ics(disciplinas: Sequence[Dict[str, Any]], periodo: Optional[str] = None) -> str:
    """Aulas da semana como eventos semanais (.ics), do primeiro ao último dia de aula do semestre."""
    vigente = semestres_referencia()["vigente"]
    periodos = carregar_calendario()["periodos"]
    periodo = periodo if periodo in periodos else vigente
    aulas = next((j for j in (periodos.get(periodo) or {}).get("janelas") or [] if j.get("tipo") == "aulas"), {})
    inicio, fim = _parse_iso(aulas.get("inicio")), _parse_iso(aulas.get("fim"))
    if not inicio or not fim:
        raise ValueError(f"Não há datas de início e fim das aulas de {periodo} no Calendário Acadêmico.")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    linhas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//SIGAA Sniper//Grade de Aulas UnB//PT-BR", "CALSCALE:GREGORIAN"]
    eventos = 0
    for d in disciplinas:
        for dia, blocos in intervalos_por_dia(para_mascara(str(d.get("horario") or ""))).items():
            # dia: 0 = domingo; isoweekday(): 7 = domingo.
            primeira = inicio.date() + timedelta(days=(dia - inicio.isoweekday()) % 7)
            for ini, final in blocos:
                chave = f"{periodo}-{d.get('codigo')}-{d.get('turma')}-{dia}-{ini}"
                uid = hashlib.sha1(chave.encode("utf-8")).hexdigest()[:16]
                linhas += [
                    "BEGIN:VEVENT", f"UID:sigaa-sniper-aula-{uid}@unb.local", f"DTSTAMP:{stamp}",
                    f"DTSTART:{primeira:%Y%m%d}T{ini // 60:02d}{ini % 60:02d}00",
                    f"DTEND:{primeira:%Y%m%d}T{final // 60:02d}{final % 60:02d}00",
                    f"RRULE:FREQ=WEEKLY;UNTIL={fim:%Y%m%d}T235959",
                    f"SUMMARY:{_texto_ics(d.get('nome') or d.get('codigo'))}",
                    f"LOCATION:{_texto_ics(d.get('local'))}",
                    f"DESCRIPTION:{_texto_ics(str(d.get('codigo')) + ' - turma ' + str(d.get('turma')))}",
                    "END:VEVENT",
                ]
                eventos += 1
    if not eventos:
        raise ValueError("Nenhuma disciplina com horário para exportar. Sincronize a Minha Matrícula primeiro.")
    return "\r\n".join(linhas + ["END:VCALENDAR"]) + "\r\n"
