"""
Planejamento acadêmico integrado à matrícula (SIGAA Sniper 7.0.0).

Combina os conceitos do otimizador do Followw (múltiplos planos, pesos,
heurística MRV, diagnóstico de impossibilidades) e do projeto do Mário
(branch-and-bound, turmas alternativas, explicação de itens deixados de fora),
aprimorados com máscara de bits de 105 bits (`app.core.horarios`) para detecção
de choques em O(1) e integração direta ao motor do SIGAA Sniper.

Regras de segurança:
  - 100% local: nunca consulta o SIGAA durante o cálculo das combinações.
  - Nunca executa operações acadêmicas por conta própria sem autorização.
  - Verifica se o estudante já cursa a disciplina em `Minha Matrícula` antes de
    converter o plano em tarefas de monitoramento.
"""
from __future__ import annotations

import copy
import json
import os
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from app.core.catalogo import normalizar_texto, obter_turmas_por_codigo, semestres_referencia
from app.core.config import Disciplina, PRIORIDADES
from app.core.horarios import (
    humano as horario_humano,
    mascara_de_regras_proibidas,
    metricas_mascara,
    montar_grade_semanal,
    para_mascara,
)
from app.core.requisitos import normalizar_codigo, verificar_elegibilidade
from app.utils.paths import pasta_config

ARQUIVO_PLANOS = "planos.json"
MAX_PLANOS = 12

_lock = threading.RLock()

PESO_PRIORIDADE = {"alta": 3, "normal": 2, "baixa": 1}

PREFERENCIAS_PADRAO: Dict[str, Any] = {
    "professores_preferidos": [],
    "professores_evitados": [],
    "turmas_excluidas": [],
    "horarios_indisponiveis": [],
    "turnos_evitados": [],
    "dias_bloqueados": [],
    "carga_min_creditos": 0,
    "carga_max_creditos": 32,
    "max_disciplinas": 0,
    "minimizar_dias": True,
    "minimizar_janelas": True,
    "exigir_vagas": False,
    "respeitar_prerequisitos": True,
}


# As listas que a pessoa edita, com o mesmo texto na janela e no terminal (a Web tem os mesmos campos).
PREFERENCIAS_EM_LISTA: Dict[str, str] = {
    "professores_preferidos": "Professores preferidos (ex: Maristela, Mauricio)",
    "professores_evitados": "Professores evitados",
    "horarios_indisponiveis": "Horários em que não pode (ex: 35T123456, 6N1234)",
    "turmas_excluidas": "Turmas excluídas (ex: CIC0090-02)",
    "turnos_evitados": "Turnos a evitar (M, T, N)",
}


def lista_de_texto(texto: str) -> List[str]:
    return [p.strip() for p in texto.split(",") if p.strip()]


def _caminho_planos() -> str:
    return os.path.join(pasta_config(), ARQUIVO_PLANOS)


def _salvar_arquivo(dados: Dict[str, Any]) -> None:
    caminho = _caminho_planos()
    with _lock:
        tmp = f"{caminho}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=2)
        os.replace(tmp, caminho)


def carregar_planos() -> List[Dict[str, Any]]:
    caminho = _caminho_planos()
    if not os.path.isfile(caminho):
        return []
    try:
        with open(caminho, "r", encoding="utf-8") as f:
            dados = json.load(f)
        planos = dados.get("planos") if isinstance(dados, dict) else dados
        return [p for p in (planos or []) if isinstance(p, dict) and p.get("id")]
    except (OSError, json.JSONDecodeError):
        return []


def _normalizar_plano(dados: Dict[str, Any], existente: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    nome = str(dados.get("nome") or (existente or {}).get("nome") or "Plano de Matrícula").strip()[:80]
    periodo = str(dados.get("periodo") or (existente or {}).get("periodo") or semestres_referencia()["vigente"]).strip()
    prefs_in = dados.get("preferencias") if isinstance(dados.get("preferencias"), dict) else {}
    prefs_base = copy.deepcopy(PREFERENCIAS_PADRAO)
    if existente and isinstance(existente.get("preferencias"), dict):
        prefs_base.update(existente["preferencias"])
    prefs_base.update(prefs_in)
    # Saneamento de tipos
    for lista_k in ("professores_preferidos", "professores_evitados", "turmas_excluidas",
                    "horarios_indisponiveis", "turnos_evitados", "dias_bloqueados"):
        val = prefs_base.get(lista_k)
        if isinstance(val, str):
            val = [p.strip() for p in val.split(",") if p.strip()]
        prefs_base[lista_k] = [str(x).strip() for x in (val or []) if str(x).strip()]
    prefs_base["carga_min_creditos"] = max(0, min(60, int(prefs_base.get("carga_min_creditos") or 0)))
    prefs_base["carga_max_creditos"] = max(0, min(60, int(prefs_base.get("carga_max_creditos") or 32)))
    prefs_base["max_disciplinas"] = max(0, min(20, int(prefs_base.get("max_disciplinas") or 0)))
    for bk in ("minimizar_dias", "minimizar_janelas", "exigir_vagas", "respeitar_prerequisitos"):
        prefs_base[bk] = bool(prefs_base.get(bk))

    itens_raw = dados.get("itens") if "itens" in dados else (existente or {}).get("itens", [])
    itens_norm: List[Dict[str, Any]] = []
    codigos_vistos: Set[str] = set()
    for it in itens_raw or []:
        if not isinstance(it, dict):
            continue
        cod = normalizar_codigo(str(it.get("codigo") or ""))
        if not cod or cod in codigos_vistos:
            continue
        codigos_vistos.add(cod)
        prio = str(it.get("prioridade") or "normal").strip().lower()
        if prio not in PRIORIDADES:
            prio = "normal"
        principais = [str(t).strip() for t in (it.get("turmas_principais") or []) if str(t).strip()]
        alternativas = [str(t).strip() for t in (it.get("turmas_alternativas") or []) if str(t).strip() and str(t).strip() not in principais]
        itens_norm.append({
            "codigo": cod,
            "nome": str(it.get("nome") or cod).strip(),
            "departamento_id": int(it.get("departamento_id") or 0),
            "turmas_principais": principais,
            "turmas_alternativas": alternativas,
            "prioridade": prio,
            "obrigatoria": bool(it.get("obrigatoria", False)),
            "creditos": max(1, int(it.get("creditos") or 4)),
            "prerequisitos": str(it.get("prerequisitos") or "").strip(),
            "corequisitos": str(it.get("corequisitos") or "").strip(),
            "equivalencias": str(it.get("equivalencias") or "").strip(),
            # Opcional: turmas detalhadas embarcadas no plano (útil offline/importação)
            "turmas_detalhes": list(it.get("turmas_detalhes") or []),
        })

    agora = time.time()
    return {
        "id": str(dados.get("id") or (existente or {}).get("id") or uuid.uuid4().hex[:10]),
        "nome": nome,
        "periodo": periodo,
        "itens": itens_norm,
        "preferencias": prefs_base,
        "criado_em": (existente or {}).get("criado_em") or agora,
        "atualizado_em": agora,
    }


def salvar_plano(dados: Dict[str, Any]) -> Dict[str, Any]:
    with _lock:
        planos = carregar_planos()
        pid = dados.get("id")
        idx = next((i for i, p in enumerate(planos) if p["id"] == pid), None)
        if idx is None and len(planos) >= MAX_PLANOS:
            raise ValueError(f"Limite de {MAX_PLANOS} planos atingido. Remova ou sobrescreva um plano existente.")
        existente = planos[idx] if idx is not None else None
        plano = _normalizar_plano(dados, existente)
        if idx is not None:
            planos[idx] = plano
        else:
            planos.append(plano)
        _salvar_arquivo({"versao": 1, "planos": planos})
    from app.core import auditoria
    auditoria.registrar("plano_salvo", detalhe=f"{plano['nome']} ({len(plano['itens'])} disciplina(s))")
    return plano


def obter_plano(plano_id: str) -> Optional[Dict[str, Any]]:
    return next((p for p in carregar_planos() if p["id"] == plano_id), None)


def remover_plano(plano_id: str) -> bool:
    with _lock:
        planos = carregar_planos()
        novos = [p for p in planos if p["id"] != plano_id]
        if len(novos) == len(planos):
            return False
        _salvar_arquivo({"versao": 1, "planos": novos})
    return True


def duplicar_plano(plano_id: str, novo_nome: Optional[str] = None) -> Dict[str, Any]:
    """Cria uma cópia independente de um plano existente."""
    orig = obter_plano(plano_id)
    if not orig:
        raise ValueError("Plano não encontrado para duplicação.")
    copia = copy.deepcopy(orig)
    copia.pop("id", None)
    copia["nome"] = (novo_nome or f"{orig['nome']} (cópia)").strip()[:80]
    return salvar_plano(copia)


def exportar_plano_json(plano_id: str) -> str:
    from app.versao import VERSAO_APP
    plano = obter_plano(plano_id)
    if not plano:
        raise ValueError("Plano não encontrado.")
    copia = copy.deepcopy(plano)
    copia["exportado_por"] = f"SIGAA Sniper {VERSAO_APP}"
    return json.dumps(copia, ensure_ascii=False, indent=2)


def importar_plano_json(texto_json: str) -> Dict[str, Any]:
    try:
        dados = json.loads(texto_json)
    except json.JSONDecodeError as e:
        raise ValueError(f"JSON do plano inválido: {e.msg}")
    if not isinstance(dados, dict) or not isinstance(dados.get("itens"), list):
        raise ValueError("Formato de plano inválido: esperado objeto com lista 'itens'.")
    # Segurança: recusa arquivos com chaves suspeitas de credenciais
    chaves_proibidas = {"senha", "password", "cpf", "token", "telegram_token", "webhook_url"}
    texto_chaves = {str(k).lower() for k in dados.keys()}
    if texto_chaves & chaves_proibidas:
        raise ValueError("Arquivo recusado: contém campos sensíveis não permitidos em um plano.")
    dados = dict(dados)
    dados.pop("id", None)  # gera novo ID para não sobrescrever plano local por acidente
    return salvar_plano(dados)


# ── Motor de Otimização de Grades (Bitmask 105-bit + MRV + Branch & Bound) ──

@dataclass(frozen=True)
class _OpcaoTurma:
    codigo: str
    nome: str
    turma: str
    departamento_id: int
    professor: str
    horario: str
    local: str
    vagas_disponiveis: int
    creditos: int
    mascara: int
    eh_principal: bool
    bonus_professor: float
    prerequisitos: str
    corequisitos: str


def _resolver_opcoes_item(
    item: Dict[str, Any],
    periodo: str,
    catalogo_extra: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> List[Dict[str, Any]]:
    cod = item["codigo"]
    if catalogo_extra and cod in catalogo_extra:
        candidatas = list(catalogo_extra[cod])
    else:
        candidatas = obter_turmas_por_codigo(cod, periodo=periodo) or obter_turmas_por_codigo(cod)
    if not candidatas and item.get("turmas_detalhes"):
        candidatas = list(item["turmas_detalhes"])

    principais = set(item.get("turmas_principais") or [])
    alternativas = set(item.get("turmas_alternativas") or [])
    permitidas = principais | alternativas
    if permitidas and candidatas:
        filtradas = [t for t in candidatas if str(t.get("turma")).strip() in permitidas or str(t.get("turma")).strip().zfill(2) in permitidas]
        if filtradas:
            candidatas = filtradas
    return candidatas


def otimizar_plano(
    plano: Dict[str, Any],
    grade_fixa: Sequence[Dict[str, Any]] = (),
    cumpridas: Sequence[str] = (),
    catalogo_extra: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    limite_solucoes: int = 5,
    max_nos: int = 80_000,
    max_ms: float = 500.0,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """Calcula as melhores combinações de turmas localmente com bitmask 105-bit.

    Retorna:
      - `solucoes`: top-K grades ordenadas por pontuação documentada;
      - `bloqueadas`: disciplinas eliminadas antes da busca e o motivo;
      - `conflitos_obrigatorias`: pares de obrigatórias que chocam entre si ou com a grade fixa;
      - `estatisticas`: nós explorados, tempo em ms, truncamento por limite.
    """
    t0 = time.perf_counter()
    prefs = {**PREFERENCIAS_PADRAO, **(plano.get("preferencias") or {})}
    periodo = plano.get("periodo") or semestres_referencia()["vigente"]

    mascara_fixa = 0
    codigos_fixos: Set[str] = set()
    creditos_fixos = 0
    for g in grade_fixa or ():
        mascara_fixa |= para_mascara(str(g.get("horario") or ""))
        cod_g = normalizar_codigo(str(g.get("codigo") or ""))
        if cod_g:
            codigos_fixos.add(cod_g)
        creditos_fixos += int(g.get("creditos") or 0)

    mascara_proibida = mascara_de_regras_proibidas(
        horarios_proibidos=prefs.get("horarios_indisponiveis") or (),
        turnos_evitados=(),  # turnos_evitados penalizam pontuação (ou bloqueiam via horarios_indisponiveis)
        dias_bloqueados=prefs.get("dias_bloqueados") or (),
    )
    turnos_evitados = {str(t).strip().upper()[:1] for t in (prefs.get("turnos_evitados") or ()) if str(t).strip()}
    excluidas = {normalizar_texto(x).replace(" ", "") for x in (prefs.get("turmas_excluidas") or ())}
    profs_pref = [normalizar_texto(p) for p in (prefs.get("professores_preferidos") or ()) if p.strip()]
    profs_evit = [normalizar_texto(p) for p in (prefs.get("professores_evitados") or ()) if p.strip()]

    cumpridas_set = {normalizar_codigo(c) for c in cumpridas if normalizar_codigo(c)}
    itens = list(plano.get("itens") or [])
    mapa_equivalencias = {it["codigo"]: it.get("equivalencias", "") for it in itens if it.get("equivalencias")}

    bloqueadas: Dict[str, str] = {}
    grupos_busca: List[Tuple[Dict[str, Any], List[_OpcaoTurma]]] = []

    for it in itens:
        cod = normalizar_codigo(it["codigo"])
        if cod in codigos_fixos:
            bloqueadas[cod] = "Já está matriculado nesta disciplina em Minha Matrícula."
            continue
        if prefs.get("respeitar_prerequisitos") and it.get("prerequisitos"):
            elig = verificar_elegibilidade(
                cod,
                prerequisitos=it.get("prerequisitos", ""),
                corequisitos="",
                cumpridas=cumpridas_set,
                equivalencias=mapa_equivalencias,
            )
            if not elig["prerequisito"]["atendido"]:
                bloqueadas[cod] = f"Pré-requisito pendente: {', '.join(elig['prerequisito']['faltantes'])}"
                continue

        candidatas_raw = _resolver_opcoes_item(it, periodo, catalogo_extra)
        if not candidatas_raw:
            bloqueadas[cod] = "Nenhuma turma encontrada no catálogo local para esta disciplina."
            continue

        principais = {str(t).strip().zfill(2) for t in (it.get("turmas_principais") or [])}
        opcoes_validas: List[_OpcaoTurma] = []
        razoes_desc: List[str] = []

        for raw in candidatas_raw:
            turma = str(raw.get("turma") or "").strip()
            chave_t = normalizar_texto(f"{cod}-{turma}").replace(" ", "")
            if chave_t in excluidas or normalizar_texto(f"{cod}-{turma.zfill(2)}").replace(" ", "") in excluidas:
                razoes_desc.append(f"T{turma}: excluída")
                continue
            vagas = int(raw.get("vagas_disponiveis") or 0)
            if prefs.get("exigir_vagas") and vagas <= 0:
                razoes_desc.append(f"T{turma}: sem vaga no cache")
                continue
            hor = str(raw.get("horario") or "")
            mask = para_mascara(hor)
            if mask & mascara_fixa:
                razoes_desc.append(f"T{turma}: choca com Minha Matrícula")
                continue
            if mask & mascara_proibida:
                razoes_desc.append(f"T{turma}: horário/dia indisponível")
                continue
            prof_txt = str(raw.get("professor") or "A definir")
            prof_norm = normalizar_texto(prof_txt)
            bonus_prof = 0.0
            if any(p in prof_norm for p in profs_pref):
                bonus_prof += 35.0
            if any(p in prof_norm for p in profs_evit):
                bonus_prof -= 60.0

            eh_princ = (not principais) or (turma.zfill(2) in principais) or (turma in principais)
            if eh_princ:
                bonus_prof += 15.0

            cred = int(raw.get("creditos") or it.get("creditos") or 4)
            opcoes_validas.append(_OpcaoTurma(
                codigo=cod,
                nome=str(raw.get("nome") or it.get("nome") or cod),
                turma=turma,
                departamento_id=int(raw.get("departamento_id") or it.get("departamento_id") or 0),
                professor=prof_txt,
                horario=hor,
                local=str(raw.get("local") or "A definir"),
                vagas_disponiveis=vagas,
                creditos=cred,
                mascara=mask,
                eh_principal=eh_princ,
                bonus_professor=bonus_prof,
                prerequisitos=str(raw.get("prerequisitos") or it.get("prerequisitos") or ""),
                corequisitos=str(raw.get("corequisitos") or it.get("corequisitos") or ""),
            ))

        if not opcoes_validas:
            bloqueadas[cod] = "; ".join(razoes_desc[:4]) or "Nenhuma turma compatível com as restrições."
            continue

        # Ordena opções da melhor para a pior para podar mais rápido
        opcoes_validas.sort(key=lambda o: (-o.bonus_professor, -o.vagas_disponiveis, o.turma))
        grupos_busca.append((it, opcoes_validas))

    # Diagnóstico de conflito entre disciplinas obrigatórias
    conflitos_obrigatorias: List[str] = []
    obrigatorias_bloqueadas = [it["codigo"] for it in itens if it.get("obrigatoria") and it["codigo"] in bloqueadas]
    for c in obrigatorias_bloqueadas:
        conflitos_obrigatorias.append(f"Obrigatória {c} inviável: {bloqueadas[c]}")

    obrig_grupos = [(it, ops) for it, ops in grupos_busca if it.get("obrigatoria")]
    for i in range(len(obrig_grupos)):
        for j in range(i + 1, len(obrig_grupos)):
            it_a, ops_a = obrig_grupos[i]
            it_b, ops_b = obrig_grupos[j]
            if not any((a.mascara & b.mascara) == 0 for a in ops_a for b in ops_b):
                conflitos_obrigatorias.append(
                    f"Conflito insolúvel entre obrigatórias {it_a['codigo']} e {it_b['codigo']}: todas as turmas chocam."
                )

    # Ordenação MRV: obrigatórias primeiro, depois menos opções, depois maior prioridade
    grupos_busca.sort(key=lambda g: (0 if g[0].get("obrigatoria") else 1, len(g[1]), -PESO_PRIORIDADE.get(g[0].get("prioridade", "normal"), 2), g[0]["codigo"]))

    max_cred = int(prefs.get("carga_max_creditos") or 32)
    min_cred = int(prefs.get("carga_min_creditos") or 0)
    max_disc = int(prefs.get("max_disciplinas") or 0)
    min_dias = bool(prefs.get("minimizar_dias", True))
    min_janelas = bool(prefs.get("minimizar_janelas", True))

    # Pré-cálculo de limite superior admissível para poda branch-and-bound
    pesos_max = []
    for it, ops in grupos_busca:
        peso_p = PESO_PRIORIDADE.get(it.get("prioridade", "normal"), 2)
        melhor_b = max((o.bonus_professor + min(o.vagas_disponiveis, 30) * 0.5) for o in ops)
        pesos_max.append(200.0 * peso_p + max(0.0, melhor_b))
    sufixo_max = [0.0] * (len(grupos_busca) + 1)
    for idx in range(len(grupos_busca) - 1, -1, -1):
        sufixo_max[idx] = sufixo_max[idx + 1] + pesos_max[idx]

    melhores: List[Tuple[float, List[_OpcaoTurma], int]] = []
    nos = 0
    truncado = False
    motivo_truncamento: Optional[str] = None
    pior_top = float("-inf")
    cap_interna = max(limite_solucoes * 4, 12)
    peso_por_cod = {it["codigo"]: PESO_PRIORIDADE.get(it.get("prioridade", "normal"), 2) for it, _ops in grupos_busca}

    def pontuar(sel: List[_OpcaoTurma], mask_total: int) -> Tuple[float, Dict[str, Any]]:
        met = metricas_mascara(mask_total)
        score = 0.0
        for op in sel:
            peso = peso_por_cod.get(op.codigo, 2)
            score += 200.0 * peso + op.bonus_professor + min(op.vagas_disponiveis, 30) * 0.5
        if min_dias:
            score -= met["dias_campus"] * 25.0
        if min_janelas:
            score -= met["janelas_min"] * 0.25
        for t_ev in turnos_evitados:
            score -= met["turnos_min"].get(t_ev, 0) * 0.4
        score -= met["desvio_diario_min"] * 0.05
        return round(score, 2), met

    def coreqs_validos(sel: List[_OpcaoTurma]) -> bool:
        if not prefs.get("respeitar_prerequisitos"):
            return True
        escolhidos_cod = codigos_fixos | {op.codigo for op in sel}
        for op in sel:
            if op.corequisitos:
                elig = verificar_elegibilidade(
                    op.codigo,
                    prerequisitos="",
                    corequisitos=op.corequisitos,
                    cumpridas=cumpridas_set,
                    cursando_ou_planejadas=escolhidos_cod,
                    equivalencias=mapa_equivalencias,
                )
                if not elig["corequisito"]["atendido"]:
                    return False
        return True

    def dfs(idx: int, sel: List[_OpcaoTurma], mask_usada: int, cred_atual: int, score_parcial_otimista: float) -> None:
        nonlocal nos, truncado, motivo_truncamento, pior_top
        nos += 1
        if cancel_event and cancel_event.is_set():
            truncado = True
            motivo_truncamento = "cancelado"
            return
        if nos > max_nos:
            truncado = True
            motivo_truncamento = "limite_nos"
            return
        if nos % 256 == 0 and (time.perf_counter() - t0) * 1000.0 > max_ms:
            truncado = True
            motivo_truncamento = "limite_tempo"
            return
        if len(melhores) >= cap_interna and (score_parcial_otimista + sufixo_max[idx]) <= pior_top:
            return

        if idx == len(grupos_busca):
            if cred_atual + creditos_fixos < min_cred:
                return
            if not coreqs_validos(sel):
                return
            score, _ = pontuar(sel, mask_usada | mascara_fixa)
            if len(melhores) < cap_interna or score > pior_top:
                melhores.append((score, list(sel), mask_usada))
                melhores.sort(key=lambda x: -x[0])
                if len(melhores) > cap_interna:
                    melhores.pop()
                pior_top = melhores[-1][0]
            return

        it, opcoes = grupos_busca[idx]
        peso = PESO_PRIORIDADE.get(it.get("prioridade", "normal"), 2)

        if not max_disc or len(sel) < max_disc:
            for op in opcoes:
                if op.mascara & mask_usada:
                    continue
                if max_cred > 0 and (cred_atual + creditos_fixos + op.creditos) > max_cred:
                    continue
                ganho = 200.0 * peso + op.bonus_professor + min(op.vagas_disponiveis, 30) * 0.5
                sel.append(op)
                dfs(idx + 1, sel, mask_usada | op.mascara, cred_atual + op.creditos, score_parcial_otimista + ganho)
                sel.pop()
                if truncado:
                    return

        if not it.get("obrigatoria"):
            dfs(idx + 1, sel, mask_usada, cred_atual, score_parcial_otimista)

    if not obrigatorias_bloqueadas and not conflitos_obrigatorias:
        dfs(0, [], 0, 0, 0.0)

    # Deduplica por conjunto (codigo, turma) e formata top-K
    solucoes_out: List[Dict[str, Any]] = []
    vistas: Set[Tuple[Tuple[str, str], ...]] = set()
    for score, sel, mask_sel in melhores:
        assinatura = tuple(sorted((o.codigo, o.turma) for o in sel))
        if assinatura in vistas:
            continue
        vistas.add(assinatura)
        escolhidos_cod = {o.codigo for o in sel}
        fora: List[str] = []
        motivos_fora: Dict[str, str] = {}
        for it in itens:
            c = it["codigo"]
            if c in escolhidos_cod:
                continue
            fora.append(c)
            if c in bloqueadas:
                motivos_fora[c] = bloqueadas[c]
            else:
                # Verifica motivo real (choque vs limite de créditos vs pontuação)
                ops_c = next((g[1] for g in grupos_busca if g[0]["codigo"] == c), [])
                if ops_c and all((o.mascara & mask_sel) != 0 for o in ops_c):
                    motivos_fora[c] = "Todas as turmas disponíveis chocam com outra disciplina escolhida."
                elif max_cred > 0 and (sum(o.creditos for o in sel) + creditos_fixos + it.get("creditos", 4)) > max_cred:
                    motivos_fora[c] = f"Excederia o limite de {max_cred} créditos."
                else:
                    motivos_fora[c] = "Preterida por outra combinação com pontuação/preferências melhores."

        escolhidas_dict = [
            {
                "codigo": o.codigo,
                "nome": o.nome,
                "turma": o.turma,
                "departamento_id": o.departamento_id,
                "professor": o.professor,
                "horario": o.horario,
                "horario_humano": horario_humano(o.horario),
                "local": o.local,
                "vagas_disponiveis": o.vagas_disponiveis,
                "creditos": o.creditos,
                "eh_principal": o.eh_principal,
                "status": "planejada",
            }
            for o in sel
        ]
        itens_grade = [dict(g, status="confirmada") for g in (grade_fixa or ())] + escolhidas_dict
        met = metricas_mascara(mask_sel | mascara_fixa)
        solucoes_out.append({
            "pontuacao": score,
            "escolhidas": escolhidas_dict,
            "fora": fora,
            "motivos_fora": motivos_fora,
            "creditos_planejados": sum(o.creditos for o in sel),
            "creditos_total_com_matricula": sum(o.creditos for o in sel) + creditos_fixos,
            "metricas": met,
            "grade": montar_grade_semanal(itens_grade),
        })
        if len(solucoes_out) >= limite_solucoes:
            break

    return {
        "plano_id": plano.get("id"),
        "plano_nome": plano.get("nome"),
        "periodo": periodo,
        "solucoes": solucoes_out,
        "bloqueadas": bloqueadas,
        "conflitos_obrigatorias": conflitos_obrigatorias,
        "estatisticas": {
            "nos_explorados": nos,
            "tempo_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "truncado": truncado,
            "exata": not truncado,
            "motivo_truncamento": motivo_truncamento,
            "total_disciplinas_plano": len(itens),
        },
    }


def converter_plano_para_motor(
    plano: Dict[str, Any],
    solucao_escolhida: Optional[Dict[str, Any]] = None,
    matriculadas: Sequence[Dict[str, Any]] = (),
    incluir_alternativas: bool = True,
) -> Dict[str, Any]:
    """Converte um plano aprovado em tarefas prontas para o motor do SIGAA Sniper
    (com grupos de alternativas e prioridades), verificando antes o que já está
    matriculado em `Minha Matrícula`. Nunca inicia execução sozinho."""
    codigos_matriculados = {normalizar_codigo(str(m.get("codigo") or "")) for m in (matriculadas or ())}
    periodo = plano.get("periodo") or semestres_referencia()["vigente"]

    disciplinas_novas: List[Disciplina] = []
    ignoradas_ja_matriculadas: List[str] = []
    avisos: List[str] = []

    escolhidas_por_cod: Dict[str, Dict[str, Any]] = {}
    if solucao_escolhida:
        for e in solucao_escolhida.get("escolhidas") or []:
            escolhidas_por_cod[normalizar_codigo(e["codigo"])] = e

    for it in plano.get("itens") or []:
        cod = normalizar_codigo(it["codigo"])
        if cod in codigos_matriculados:
            ignoradas_ja_matriculadas.append(cod)
            continue

        turmas_alvo: List[str] = []
        if cod in escolhidas_por_cod:
            turmas_alvo.append(str(escolhidas_por_cod[cod]["turma"]))
        for t in it.get("turmas_principais") or []:
            if str(t) not in turmas_alvo:
                turmas_alvo.append(str(t))
        if incluir_alternativas:
            for t in it.get("turmas_alternativas") or []:
                if str(t) not in turmas_alvo:
                    turmas_alvo.append(str(t))

        cat_turmas = {str(c["turma"]): c for c in obter_turmas_por_codigo(cod, periodo=periodo)}
        if not turmas_alvo and cat_turmas:
            turmas_alvo = list(cat_turmas.keys())[:2]

        if not turmas_alvo:
            avisos.append(f"{cod}: nenhuma turma selecionada ou encontrada no catálogo.")
            continue

        grupo = cod.lower() if len(turmas_alvo) > 1 else ""
        prio = it.get("prioridade", "normal")
        if prio not in PRIORIDADES:
            prio = "normal"

        for idx_t, t_cod in enumerate(turmas_alvo):
            meta_cat = cat_turmas.get(t_cod) or cat_turmas.get(t_cod.zfill(2)) or escolhidas_por_cod.get(cod) or {}
            dep_id = int(meta_cat.get("departamento_id") or it.get("departamento_id") or 0)
            if dep_id <= 0:
                avisos.append(f"{cod}-{t_cod}: departamento não identificado — preencha antes de iniciar.")
                continue
            prio_t = prio if idx_t == 0 else ("normal" if prio == "alta" else "baixa")
            disciplinas_novas.append(Disciplina(
                codigo=cod,
                turma=t_cod.zfill(2) if t_cod.isdecimal() and len(t_cod) == 1 else t_cod,
                departamento=dep_id,
                ativa=True,
                professor=str(meta_cat.get("professor") or ""),
                grupo=grupo,
                prioridade=prio_t,
                nome=str(meta_cat.get("nome") or it.get("nome") or ""),
                horario=str(meta_cat.get("horario") or ""),
                local=str(meta_cat.get("local") or ""),
                creditos=int(meta_cat.get("creditos") or it.get("creditos") or 4),
                periodo=periodo,
            ))

    return {
        "disciplinas": disciplinas_novas,
        "ignoradas_ja_matriculadas": ignoradas_ja_matriculadas,
        "avisos": avisos,
        "recomendacao_seguranca": "Modo somente monitoramento ou DRY RUN recomendado ao aplicar o plano.",
    }
