"""
Parser e avaliador booleano de pré-requisitos, co-requisitos e equivalências do SIGAA.

Suporta expressões oficiais do SIGAA da UnB com `E`, `OU` e parênteses aninhados,
por exemplo: `( ( MAT0025 E CIC0004 ) OU FGA0157 )`.

Implementação 100% independente inspirada nos conceitos de AST/DNF do Followw e
da validação conservadora do projeto do Mário:
  - Se a expressão for válida, resolve a lógica booleana exata (`E` tem maior
    precedência que `OU`).
  - Se a expressão vier malformada/inesperada, adota fallback conservador (exige
    todos os códigos encontrados, sinalizando `parse_ok=False`) para nunca dar
    falso sinal verde em pré-requisito desconhecido.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple, Union

_RE_CODIGO = re.compile(r"^[A-Z]{2,6}\d{3,6}$")
_RE_TOKEN = re.compile(r"[A-Z]{2,6}\d{3,6}|\bE\b|\bOU\b|\(|\)")

AstNo = Union[bool, str, Tuple[str, List["AstNo"]]]


def normalizar_codigo(codigo: str) -> str:
    return re.sub(r"\s+", "", (codigo or "").upper())


def tokenizar(expressao: str) -> List[str]:
    if not expressao:
        return []
    return _RE_TOKEN.findall(str(expressao).upper())


def parse_expressao(expressao: str) -> Tuple[AstNo, bool]:
    """Retorna `(ast, parse_ok)`. Expressão vazia ou '-' retorna `(True, True)`."""
    toks = tokenizar(expressao)
    if not toks or not any(_RE_CODIGO.match(t) for t in toks):
        return True, True

    pos = 0

    def atual() -> Optional[str]:
        return toks[pos] if pos < len(toks) else None

    def consumir(esperado: Optional[str] = None) -> str:
        nonlocal pos
        tok = atual()
        if tok is None or (esperado is not None and tok != esperado):
            raise ValueError(f"Esperado {esperado!r}, recebido {tok!r}")
        pos += 1
        return tok

    def fator() -> AstNo:
        tok = atual()
        if tok == "(":
            consumir("(")
            no = expr_ou()
            consumir(")")
            return no
        if tok and _RE_CODIGO.match(tok):
            return consumir()
        raise ValueError(f"Token inesperado: {tok!r}")

    def termo_e() -> AstNo:
        filhos: List[AstNo] = [fator()]
        while atual() == "E":
            consumir("E")
            filhos.append(fator())
        return filhos[0] if len(filhos) == 1 else ("E", filhos)

    def expr_ou() -> AstNo:
        filhos: List[AstNo] = [termo_e()]
        while atual() == "OU":
            consumir("OU")
            filhos.append(termo_e())
        return filhos[0] if len(filhos) == 1 else ("OU", filhos)

    try:
        arvore = expr_ou()
        if pos != len(toks):
            raise ValueError("Tokens excedentes")
        return arvore, True
    except ValueError:
        codigos = list(dict.fromkeys(t for t in toks if _RE_CODIGO.match(t)))
        if not codigos:
            return True, True
        if len(codigos) == 1:
            return codigos[0], False
        return ("E", codigos), False


def extrair_codigos(ast: AstNo) -> Set[str]:
    if isinstance(ast, bool):
        return set()
    if isinstance(ast, str):
        return {ast}
    _, filhos = ast
    out: Set[str] = set()
    for f in filhos:
        out |= extrair_codigos(f)
    return out


def para_dnf(ast: AstNo, limite_clausulas: int = 64) -> List[List[str]]:
    """Converte AST para Forma Normal Disjuntiva (`[[A, B], [C]]` = `(A E B) OU C`)."""
    if ast is True:
        return []
    if ast is False:
        return []
    if isinstance(ast, str):
        return [[ast]]
    op, filhos = ast
    if op == "OU":
        clausulas: List[List[str]] = []
        for f in filhos:
            for c in para_dnf(f, limite_clausulas):
                if c not in clausulas:
                    clausulas.append(c)
                if len(clausulas) >= limite_clausulas:
                    return clausulas
        return clausulas
    # op == "E": produto cartesiano
    acc: List[List[str]] = [[]]
    for f in filhos:
        sub = para_dnf(f, limite_clausulas)
        if not sub:
            continue
        novo: List[List[str]] = []
        for a in acc:
            for b in sub:
                combinado = list(dict.fromkeys(a + b))
                if combinado not in novo:
                    novo.append(combinado)
                if len(novo) >= limite_clausulas:
                    break
            if len(novo) >= limite_clausulas:
                break
        acc = novo
    return [c for c in acc if c]


def avaliar_ast(ast: AstNo, conjunto: Set[str]) -> bool:
    if isinstance(ast, bool):
        return ast
    if isinstance(ast, str):
        return ast in conjunto
    op, filhos = ast
    if op == "E":
        return all(avaliar_ast(f, conjunto) for f in filhos)
    return any(avaliar_ast(f, conjunto) for f in filhos)


def expandir_equivalencias(cumpridas: Iterable[str], mapa_equivalencias: Optional[Dict[str, str]] = None) -> Set[str]:
    """Expande o conjunto de disciplinas cumpridas considerando expressões de equivalência."""
    base = {normalizar_codigo(c) for c in cumpridas if normalizar_codigo(c)}
    if not mapa_equivalencias:
        return base
    mudou = True
    passos = 0
    while mudou and passos < 10:
        mudou = False
        passos += 1
        for cod, expr in mapa_equivalencias.items():
            cod_n = normalizar_codigo(cod)
            if not cod_n or cod_n in base or not expr:
                continue
            ast, _ = parse_expressao(expr)
            if ast is not True and avaliar_ast(ast, base):
                base.add(cod_n)
                mudou = True
    return base


def analisar_requisito(expressao: str, cumpridas: Iterable[str]) -> Dict[str, Any]:
    """Analisa se uma expressão de pré-requisito ou co-requisito é atendida."""
    conjunto = {normalizar_codigo(c) for c in cumpridas if normalizar_codigo(c)}
    ast, parse_ok = parse_expressao(expressao)
    atendido = avaliar_ast(ast, conjunto)
    cods = sorted(extrair_codigos(ast))
    faltantes: List[str] = []
    if not atendido:
        # Escolhe a cláusula DNF com menos disciplinas faltantes para mensagem útil
        dnf = para_dnf(ast)
        if dnf:
            melhor = min(dnf, key=lambda cl: len([c for c in cl if c not in conjunto]))
            faltantes = [c for c in melhor if c not in conjunto]
        else:
            faltantes = [c for c in cods if c not in conjunto]
    return {
        "atendido": atendido,
        "parse_ok": parse_ok,
        "codigos": cods,
        "faltantes": faltantes,
        "expressao": (expressao or "").strip(),
    }


def verificar_elegibilidade(
    codigo: str,
    prerequisitos: str = "",
    corequisitos: str = "",
    cumpridas: Iterable[str] = (),
    cursando_ou_planejadas: Iterable[str] = (),
    equivalencias: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Verifica pré-requisitos (contra `cumpridas` + equivalências) e co-requisitos
    (contra `cumpridas` ∪ `cursando_ou_planejadas`)."""
    comp_cumpridas = expandir_equivalencias(cumpridas, equivalencias)
    comp_coreq = comp_cumpridas | {normalizar_codigo(c) for c in cursando_ou_planejadas if normalizar_codigo(c)}
    pre = analisar_requisito(prerequisitos, comp_cumpridas)
    co = analisar_requisito(corequisitos, comp_coreq)
    motivos: List[str] = []
    if not pre["atendido"]:
        motivos.append(f"Pré-requisito pendente: {', '.join(pre['faltantes']) or prerequisitos}")
    if not co["atendido"]:
        motivos.append(f"Co-requisito pendente: {', '.join(co['faltantes']) or corequisitos}")
    return {
        "codigo": normalizar_codigo(codigo),
        "elegivel": pre["atendido"] and co["atendido"],
        "prerequisito": pre,
        "corequisito": co,
        "motivos": motivos,
    }
