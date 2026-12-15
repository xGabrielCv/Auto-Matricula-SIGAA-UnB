"""
Módulo canônico de horários do SIGAA da UnB (SIGAA Sniper 7.0.0).

Unifica a tabela oficial de horários da UnB (M1-M5, T1-T6, N1-N4) com uma
representação em máscara de bits de 105 bits (7 dias x 15 horários) para
detecção de conflitos em O(1) — usada pelo Planejador, Catálogo e Minha Matrícula.

Mapeamento de slots (0..14 por dia):
  M1..M5 -> 0..4   (08:00-08:55 .. 12:00-12:55)
  T1..T6 -> 5..10  (12:55-13:50 .. 18:00-18:55)
  N1..N4 -> 11..14 (19:00-19:50 .. 21:40-22:30)
Dias SIGAA: 1=Dom, 2=Seg, 3=Ter, 4=Qua, 5=Qui, 6=Sex, 7=Sáb -> índice 0..6.
Bit = (dia_idx * 15) + slot_idx.
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

DIAS_SIGAA: Dict[str, Tuple[int, str, str]] = {
    "1": (0, "Dom", "Domingo"),
    "2": (1, "Seg", "Segunda-feira"),
    "3": (2, "Ter", "Terça-feira"),
    "4": (3, "Qua", "Quarta-feira"),
    "5": (4, "Qui", "Quinta-feira"),
    "6": (5, "Sex", "Sexta-feira"),
    "7": (6, "Sáb", "Sábado"),
}

DIA_IDX_PARA_SIGAA = {v[0]: k for k, v in DIAS_SIGAA.items()}
DIA_IDX_PARA_CURTO = {v[0]: v[1] for v in DIAS_SIGAA.values()}

# Tabela exata de horários da UnB: (turno, numero) -> (slot_idx, inicio_min, fim_min, inicio_str, fim_str)
SLOTS_UNB: Dict[Tuple[str, str], Tuple[int, int, int, str, str]] = {
    ("M", "1"): (0, 8 * 60, 8 * 60 + 55, "08:00", "08:55"),
    ("M", "2"): (1, 8 * 60 + 55, 9 * 60 + 50, "08:55", "09:50"),
    ("M", "3"): (2, 10 * 60, 10 * 60 + 55, "10:00", "10:55"),
    ("M", "4"): (3, 10 * 60 + 55, 11 * 60 + 50, "10:55", "11:50"),
    ("M", "5"): (4, 12 * 60, 12 * 60 + 55, "12:00", "12:55"),
    ("T", "1"): (5, 12 * 60 + 55, 13 * 60 + 50, "12:55", "13:50"),
    ("T", "2"): (6, 14 * 60, 14 * 60 + 55, "14:00", "14:55"),
    ("T", "3"): (7, 14 * 60 + 55, 15 * 60 + 50, "14:55", "15:50"),
    ("T", "4"): (8, 16 * 60, 16 * 60 + 55, "16:00", "16:55"),
    ("T", "5"): (9, 16 * 60 + 55, 17 * 60 + 50, "16:55", "17:50"),
    ("T", "6"): (10, 18 * 60, 18 * 60 + 55, "18:00", "18:55"),
    ("N", "1"): (11, 19 * 60, 19 * 60 + 50, "19:00", "19:50"),
    ("N", "2"): (12, 19 * 60 + 50, 20 * 60 + 40, "19:50", "20:40"),
    ("N", "3"): (13, 20 * 60 + 50, 21 * 60 + 40, "20:50", "21:40"),
    ("N", "4"): (14, 21 * 60 + 40, 22 * 60 + 30, "21:40", "22:30"),
}

SLOT_INFO_POR_IDX: Dict[int, Tuple[str, str, int, int, str, str]] = {
    info[0]: (turno, num, info[1], info[2], info[3], info[4])
    for (turno, num), info in SLOTS_UNB.items()
}

SLOTS_POR_DIA = 15
MERGE_GAP_MINUTOS = 5  # M5->T1 (0 min) e T6->N1 (5 min) são contínuos na UnB

_RE_PARTE = re.compile(r"\b([1-7]+)([MTN])([1-6]+)\b", re.IGNORECASE)
_RE_PARENTESES_DATAS = re.compile(r"\(\s*\d{2}/\d{2}/\d{4}\s*-\s*\d{2}/\d{2}/\d{4}\s*\)")


def limpar_codigo_horario(texto: str) -> str:
    """Remove datas entre parênteses e espaços duplicados, mantendo os códigos SIGAA."""
    if not texto:
        return ""
    limpo = _RE_PARENTESES_DATAS.sub(" ", str(texto))
    partes = [f"{m.group(1)}{m.group(2).upper()}{m.group(3)}" for m in _RE_PARTE.finditer(limpo)]
    if partes:
        return " ".join(dict.fromkeys(partes))
    return " ".join(limpo.split())


@lru_cache(maxsize=4096)
def para_mascara(codigo: str) -> int:
    """Converte código SIGAA (ex: '24M12 6T34') em inteiro bitmask de 105 bits."""
    if not codigo:
        return 0
    mascara = 0
    limpo = _RE_PARENTESES_DATAS.sub(" ", str(codigo)).upper()
    for m in _RE_PARTE.finditer(limpo):
        dias, turno, slots = m.groups()
        for d in dias:
            dia_info = DIAS_SIGAA.get(d)
            if not dia_info:
                continue
            dia_base = dia_info[0] * SLOTS_POR_DIA
            for s in slots:
                slot_info = SLOTS_UNB.get((turno, s))
                if slot_info is not None:
                    mascara |= 1 << (dia_base + slot_info[0])
    return mascara


def para_blocos(codigo: str) -> Set[Tuple[str, str, str]]:
    """Retorna o conjunto {(dia_sigaa, turno, slot), ...}."""
    mascara = para_mascara(codigo)
    return mascara_para_blocos(mascara)


def mascara_para_blocos(mascara: int) -> Set[Tuple[str, str, str]]:
    blocos: Set[Tuple[str, str, str]] = set()
    m = mascara
    while m:
        lsb = m & -m
        bit = lsb.bit_length() - 1
        dia_idx, slot_idx = divmod(bit, SLOTS_POR_DIA)
        turno, num, *_ = SLOT_INFO_POR_IDX[slot_idx]
        blocos.add((DIA_IDX_PARA_SIGAA[dia_idx], turno, num))
        m ^= lsb
    return blocos


def chocam(codigo_a: str, codigo_b: str) -> bool:
    """Retorna True se dois códigos de horário se sobrepõem em qualquer slot."""
    return bool(para_mascara(codigo_a) & para_mascara(codigo_b))


def mascara_turnos(codigo: str) -> Set[str]:
    """Turnos presentes no código ('M', 'T', 'N')."""
    return turnos_da_mascara(para_mascara(codigo))


def turnos_da_mascara(mascara: int) -> Set[str]:
    turnos: Set[str] = set()
    for dia_idx in range(7):
        fatia = (mascara >> (dia_idx * SLOTS_POR_DIA)) & ((1 << SLOTS_POR_DIA) - 1)
        if not fatia:
            continue
        if fatia & 0b000000000011111:
            turnos.add("M")
        if fatia & 0b000011111100000:
            turnos.add("T")
        if fatia & 0b111100000000000:
            turnos.add("N")
    return turnos


def dias_da_mascara(mascara: int) -> List[int]:
    """Lista ordenada de índices de dia (0=Dom..6=Sáb) presentes na máscara."""
    dias = []
    for dia_idx in range(7):
        if (mascara >> (dia_idx * SLOTS_POR_DIA)) & ((1 << SLOTS_POR_DIA) - 1):
            dias.append(dia_idx)
    return dias


def intervalos_por_dia(mascara: int) -> Dict[int, List[Tuple[int, int]]]:
    """Agrupa slots consecutivos (gap <= 5 min) em intervalos (inicio_min, fim_min) por dia."""
    resultado: Dict[int, List[Tuple[int, int]]] = {}
    for dia_idx in range(7):
        fatia = (mascara >> (dia_idx * SLOTS_POR_DIA)) & ((1 << SLOTS_POR_DIA) - 1)
        if not fatia:
            continue
        brutos: List[Tuple[int, int]] = []
        for slot_idx in range(SLOTS_POR_DIA):
            if fatia & (1 << slot_idx):
                _, _, ini, fim, _, _ = SLOT_INFO_POR_IDX[slot_idx]
                if brutos and ini - brutos[-1][1] <= MERGE_GAP_MINUTOS:
                    brutos[-1] = (brutos[-1][0], fim)
                else:
                    brutos.append((ini, fim))
        resultado[dia_idx] = brutos
    return resultado


def metricas_mascara(mascara: int) -> Dict[str, Any]:
    """Calcula métricas objetivas de uma grade: dias no campus, minutos de janela
    (buracos entre aulas do mesmo dia), carga semanal em minutos e minutos por turno."""
    por_dia = intervalos_por_dia(mascara)
    dias = len(por_dia)
    janelas_min = 0
    aulas_min = 0
    minutos_por_dia: List[int] = []
    for blocos_dia in por_dia.values():
        dia_aula = 0
        for idx, (ini, fim) in enumerate(blocos_dia):
            dia_aula += fim - ini
            if idx > 0:
                gap = ini - blocos_dia[idx - 1][1]
                if gap > MERGE_GAP_MINUTOS:
                    janelas_min += gap
        aulas_min += dia_aula
        minutos_por_dia.append(dia_aula)

    turnos_min = {"M": 0, "T": 0, "N": 0}
    m = mascara
    while m:
        lsb = m & -m
        bit = lsb.bit_length() - 1
        _, slot_idx = divmod(bit, SLOTS_POR_DIA)
        turno, _, ini, fim, _, _ = SLOT_INFO_POR_IDX[slot_idx]
        turnos_min[turno] += (fim - ini)
        m ^= lsb

    desvio_diario = 0.0
    if len(minutos_por_dia) > 1:
        media = sum(minutos_por_dia) / len(minutos_por_dia)
        desvio_diario = (sum((x - media) ** 2 for x in minutos_por_dia) / len(minutos_por_dia)) ** 0.5

    return {
        "dias_campus": dias,
        "janelas_min": janelas_min,
        "aulas_min": aulas_min,
        "turnos_min": turnos_min,
        "desvio_diario_min": round(desvio_diario, 1),
        "turnos": sorted(k for k, v in turnos_min.items() if v > 0),
    }


def formatar_minutos(minutos: int) -> str:
    return f"{minutos // 60:02d}:{minutos % 60:02d}"


def humano(codigo: str) -> str:
    """Converte '24M12 6T34' em texto legível: 'Seg/Qua 08:00-09:50; Sex 14:55-16:55'."""
    mascara = para_mascara(codigo)
    if not mascara:
        return (codigo or "").strip()
    por_dia = intervalos_por_dia(mascara)
    # Agrupa dias que possuem exatamente os mesmos intervalos
    agrupado: Dict[Tuple[Tuple[int, int], ...], List[int]] = {}
    for dia_idx, ints in por_dia.items():
        chave = tuple(ints)
        agrupado.setdefault(chave, []).append(dia_idx)
    partes: List[str] = []
    for ints, dias in agrupado.items():
        dias_txt = "/".join(DIA_IDX_PARA_CURTO[d] for d in sorted(dias))
        faixas_txt = ", ".join(f"{formatar_minutos(a)}-{formatar_minutos(b)}" for a, b in ints)
        partes.append(f"{dias_txt} {faixas_txt}")
    return "; ".join(partes)


def mascara_de_regras_proibidas(
    horarios_proibidos: Sequence[str] = (),
    turnos_evitados: Sequence[str] = (),
    dias_bloqueados: Sequence[int] = (),
) -> int:
    """Constrói uma máscara de bits combinando códigos proibidos (ex: '35T123456'),
    turnos bloqueados ('M'/'T'/'N') e dias bloqueados (2..7 ou 0..6)."""
    mascara = 0
    for h in horarios_proibidos or ():
        mascara |= para_mascara(str(h))
    turnos_norm = {str(t).strip().upper()[:1] for t in (turnos_evitados or ()) if str(t).strip()}
    for dia_idx in range(7):
        base = dia_idx * SLOTS_POR_DIA
        if "M" in turnos_norm:
            mascara |= 0b000000000011111 << base
        if "T" in turnos_norm:
            mascara |= 0b000011111100000 << base
        if "N" in turnos_norm:
            mascara |= 0b111100000000000 << base
    for d in dias_bloqueados or ():
        s = str(d).strip()
        if s in DIAS_SIGAA:
            dia_idx = DIAS_SIGAA[s][0]
            mascara |= ((1 << SLOTS_POR_DIA) - 1) << (dia_idx * SLOTS_POR_DIA)
    return mascara


def montar_grade_semanal(itens: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Monta grade semanal estruturada + lista de conflitos a partir de itens contendo
    `codigo`, `turma`, `nome`, `horario`, `local`, `professor`, `status`."""
    celulas: Dict[str, List[Dict[str, Any]]] = {}
    conflitos: List[Dict[str, Any]] = []
    sem_horario: List[Dict[str, Any]] = []

    slots_ocupados: Dict[Tuple[int, int], List[Dict[str, Any]]] = {}
    mascara_total = 0

    for item in itens:
        cod_h = str(item.get("horario") or "").strip()
        m = para_mascara(cod_h)
        if not m:
            sem_horario.append(dict(item))
            continue
        mascara_total |= m
        tmp = m
        while tmp:
            lsb = tmp & -tmp
            bit = lsb.bit_length() - 1
            dia_idx, slot_idx = divmod(bit, SLOTS_POR_DIA)
            chave_celula = f"{DIA_IDX_PARA_SIGAA[dia_idx]}-{slot_idx}"
            entrada = {
                "codigo": item.get("codigo", ""),
                "turma": item.get("turma", ""),
                "nome": item.get("nome", ""),
                "local": item.get("local", ""),
                "professor": item.get("professor", ""),
                "status": item.get("status", "confirmada"),
                "horario": cod_h,
            }
            celulas.setdefault(chave_celula, []).append(entrada)
            slots_ocupados.setdefault((dia_idx, slot_idx), []).append(entrada)
            tmp ^= lsb

    pares_vistos: Set[Tuple[str, str]] = set()
    for (dia_idx, slot_idx), lista in sorted(slots_ocupados.items()):
        if len(lista) > 1:
            nomes = [f"{x['codigo']}-{x['turma']}" for x in lista]
            turno, num, _, _, ini_s, fim_s = SLOT_INFO_POR_IDX[slot_idx]
            for i in range(len(nomes)):
                for j in range(i + 1, len(nomes)):
                    par = tuple(sorted((nomes[i], nomes[j])))
                    if par not in pares_vistos:
                        pares_vistos.add(par)
                        conflitos.append({
                            "disciplina_a": par[0],
                            "disciplina_b": par[1],
                            "dia": DIA_IDX_PARA_CURTO[dia_idx],
                            "slot": f"{turno}{num}",
                            "faixa": f"{ini_s}-{fim_s}",
                            "descricao": f"Choque entre {par[0]} e {par[1]} ({DIA_IDX_PARA_CURTO[dia_idx]} {ini_s}-{fim_s})",
                        })

    linhas = []
    for slot_idx in range(SLOTS_POR_DIA):
        turno, num, _, _, ini_s, fim_s = SLOT_INFO_POR_IDX[slot_idx]
        linha_dias = {}
        tem_algo = False
        for dia_sigaa in ("2", "3", "4", "5", "6", "7"):
            chave = f"{dia_sigaa}-{slot_idx}"
            entradas = celulas.get(chave, [])
            if entradas:
                tem_algo = True
            linha_dias[dia_sigaa] = entradas
        linhas.append({
            "slot_idx": slot_idx,
            "rotulo": f"{turno}{num}",
            "faixa": f"{ini_s}-{fim_s}",
            "turno": turno,
            "vazio": not tem_algo,
            "dias": linha_dias,
        })

    return {
        "linhas": linhas,
        "conflitos": conflitos,
        "sem_horario": sem_horario,
        "metricas": metricas_mascara(mascara_total),
    }
