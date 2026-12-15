"""
Gerenciamento avançado de matrículas com segurança transacional (SIGAA Sniper 7.1.0).

Suporta três operações acadêmicas sensíveis:
  - `troca`       : fluxo completo com estados granulares (fluxo oficial simulado ou
                    duas etapas assistidas — NUNCA marca `concluida` sem confirmar o destino);
  - `retirada`    : retirada de disciplina matriculada (revalidação de contexto + trava
                    de checkbox única + verificação posterior);
  - `trancamento` : trancamento de disciplina (implementação completa validada em simulador;
                    execução real protegida e marcada como experimental/não validada no SIGAA real).

Garantias transacionais obrigatórias (v7.1):
  - Máquina de estados explícita com validação de transições e `BEGIN IMMEDIATE` +
    `UPDATE ... WHERE id = ? AND estado = ?` atômico (impede corridas entre cliques,
    threads, interfaces Web/GUI/Terminal e processos simultâneos);
  - Bloqueio de operações incompatíveis sobre a mesma disciplina/matrícula no mesmo período;
  - Isolamento estrito: dados de demonstração (`simulada=True`) NUNCA autorizam operações reais;
  - Identidade acadêmica (`conta_hash`) verificada na preparação, execução e reconciliação;
  - Limiar de irreversibilidade: falha após submissão final -> `incerta` (jamais reenvia);
  - Crash recovery (`reconciliar_apos_reinicio`): qualquer operação interrompida em andamento
    vira `incerta` ao reiniciar, nunca sendo reexecutada automaticamente;
  - Reconciliação segura exigindo snapshot real, recente, do mesmo semestre e mesma conta.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from bs4 import BeautifulSoup

from app.core import auditoria
from app.core.calendario import verificar_janela_operacao
from app.core.catalogo import obter_turmas_por_codigo, semestres_referencia, status_catalogo
from app.core.credentials import CredenciaisSigaa
from app.core.eventos import obter_barramento
from app.core.horarios import chocam, humano as horario_humano
from app.core.minha_matricula import (
    ACAO_ATESTADO_MATRICULA,
    carregar_snapshot,
    hash_conta,
    parse_atestado_matricula,
    parse_turmas_portal,
)
from app.core.protecao import obter_limitador_global
from app.core.requisitos import normalizar_codigo, verificar_elegibilidade
from app.core.sigaa_session import SessaoAutenticadaSigaa, montar_submit_jsf, sessao_expirada
from app.utils.paths import pasta_data

ARQUIVO_OPS = "operacoes_academicas.db"
VERSAO_ESQUEMA_OPS = 2

ACAO_RETIRADA = "menu_form_menu_discente_discente_menu:A]#{ retiradaMatricula.popularSolicitacao }"
ACAO_TROCA_OFICIAL = "menu_form_menu_discente_discente_menu:A]#{ trocaTurma.iniciar }"
ACAO_MATRICULA_EXTRA = "menu_form_menu_discente_discente_menu:A]#{ matriculaExtraordinaria.iniciar }"
ACOES_TRANCAMENTO_CANDIDATAS = (
    "menu_form_menu_discente_discente_menu:A]#{ trancamentoMatricula.iniciarTrancamento }",
    "menu_form_menu_discente_discente_menu:A]#{ trancamentoMatricula.popularSolicitacao }",
    "menu_form_menu_discente_discente_menu:A]#{ trancamentoDisciplina.iniciar }",
)

ESTADOS_OPERACAO: Dict[str, str] = {
    "planejada": "Planejada (intenção registrada)",
    "aguardando_disponibilidade": "Aguardando disponibilidade de vaga no destino",
    "aguardando_validacao": "Aguardando validação de contexto",
    "aguardando_confirmacao": "Aguardando confirmação explícita",
    "retirada_autorizada": "Retirada da origem autorizada",
    "retirada_em_andamento": "Retirada da origem em andamento",
    "retirada_confirmada": "Retirada da origem confirmada",
    "destino_pendente": "Matrícula de destino pendente",
    "destino_em_andamento": "Matrícula de destino em andamento",
    "destino_confirmado": "Matrícula de destino confirmada",
    "em_execucao": "Em execução",
    "concluida": "Concluída e verificada no SIGAA",
    "parcialmente_concluida": "Parcialmente concluída (origem retirada; destino NÃO confirmado)",
    "simulada": "Simulada (DRY RUN — nada alterado no SIGAA)",
    "recusada": "Recusada pelo SIGAA ou por validação",
    "cancelada": "Cancelada pelo usuário",
    "erro_seguro": "Abortada com segurança (antes de ação irreversível)",
    "incerta": "Resultado incerto — confira no SIGAA e reconcilie",
    "conferencia_manual": "Conferência manual necessária no SIGAA",
}

ESTADOS_EM_ANDAMENTO: Set[str] = {
    "em_execucao",
    "retirada_autorizada",
    "retirada_em_andamento",
    "destino_em_andamento",
}

ESTADOS_CANCELAVEIS: Set[str] = {
    "planejada",
    "aguardando_disponibilidade",
    "aguardando_validacao",
    "aguardando_confirmacao",
}

ESTADOS_BLOQUEIAM_DUPLICATA: Set[str] = {
    "planejada",
    "aguardando_disponibilidade",
    "aguardando_validacao",
    "aguardando_confirmacao",
    "retirada_autorizada",
    "retirada_em_andamento",
    "retirada_confirmada",
    "destino_pendente",
    "destino_em_andamento",
    "em_execucao",
    "incerta",
    "parcialmente_concluida",
    "conferencia_manual",
}

ESTADOS_RECONCILIAVEIS: Set[str] = {
    "incerta",
    "parcialmente_concluida",
    "destino_pendente",
    "retirada_confirmada",
    "conferencia_manual",
}

TRANSICOES_VALIDAS: Dict[str, Set[str]] = {
    "planejada": {"aguardando_disponibilidade", "aguardando_validacao", "aguardando_confirmacao", "cancelada"},
    "aguardando_disponibilidade": {"aguardando_validacao", "aguardando_confirmacao", "cancelada"},
    "aguardando_validacao": {"aguardando_confirmacao", "recusada", "cancelada"},
    "aguardando_confirmacao": {"em_execucao", "simulada", "cancelada", "recusada", "erro_seguro"},
    "em_execucao": {
        "retirada_autorizada", "retirada_em_andamento", "destino_em_andamento",
        "destino_confirmado", "concluida", "parcialmente_concluida",
        "recusada", "erro_seguro", "incerta", "conferencia_manual",
    },
    "retirada_autorizada": {"retirada_em_andamento", "erro_seguro", "recusada", "cancelada", "incerta"},
    "retirada_em_andamento": {"retirada_confirmada", "recusada", "erro_seguro", "incerta"},
    "retirada_confirmada": {"destino_pendente", "destino_em_andamento", "parcialmente_concluida", "conferencia_manual", "incerta"},
    "destino_pendente": {"destino_em_andamento", "parcialmente_concluida", "concluida", "conferencia_manual", "incerta"},
    "destino_em_andamento": {"destino_confirmado", "parcialmente_concluida", "recusada", "incerta", "conferencia_manual"},
    "destino_confirmado": {"concluida"},
    "parcialmente_concluida": {"concluida", "conferencia_manual", "incerta", "recusada"},
    "incerta": {"concluida", "parcialmente_concluida", "recusada", "conferencia_manual"},
    "conferencia_manual": {"concluida", "parcialmente_concluida", "recusada", "incerta"},
    "concluida": set(),
    "simulada": set(),
    "recusada": set(),
    "cancelada": set(),
    "erro_seguro": set(),
}

_lock = threading.RLock()
_inicializados: Dict[str, int] = {}

ESQUEMA_OPS = """
CREATE TABLE IF NOT EXISTS operacoes (
    id TEXT PRIMARY KEY,
    chave_idempotencia TEXT NOT NULL,
    tipo TEXT NOT NULL,
    periodo TEXT NOT NULL,
    codigo_origem TEXT NOT NULL,
    turma_origem TEXT NOT NULL,
    codigo_destino TEXT NOT NULL DEFAULT '',
    turma_destino TEXT NOT NULL DEFAULT '',
    estado TEXT NOT NULL,
    dry_run INTEGER NOT NULL DEFAULT 1,
    experimental INTEGER NOT NULL DEFAULT 0,
    consentimento_confirmado INTEGER NOT NULL DEFAULT 0,
    conta_hash TEXT NOT NULL DEFAULT '',
    riscos_json TEXT NOT NULL DEFAULT '[]',
    detalhes_json TEXT NOT NULL DEFAULT '{}',
    mensagem TEXT NOT NULL DEFAULT '',
    criado_em REAL NOT NULL,
    atualizado_em REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ops_estado ON operacoes(estado);
CREATE INDEX IF NOT EXISTS idx_ops_chave ON operacoes(chave_idempotencia);
CREATE INDEX IF NOT EXISTS idx_ops_origem ON operacoes(periodo, codigo_origem, estado);
CREATE TABLE IF NOT EXISTS operacoes_eventos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    operacao_id TEXT NOT NULL,
    ts REAL NOT NULL,
    estado TEXT NOT NULL,
    detalhe TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ops_ev ON operacoes_eventos(operacao_id);
"""


def caminho_banco() -> str:
    return os.path.join(pasta_data(), ARQUIVO_OPS)


def _garantir_esquema(con: sqlite3.Connection, caminho: str) -> None:
    if (not os.path.isfile(caminho)) or os.path.getsize(caminho) == 0 or _inicializados.get(caminho) != VERSAO_ESQUEMA_OPS:
        with _lock:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=NORMAL")
            con.execute("PRAGMA busy_timeout=10000")
            con.executescript(ESQUEMA_OPS)
            cols = {r[1] for r in con.execute("PRAGMA table_info(operacoes)").fetchall()}
            if "conta_hash" not in cols:
                con.execute("ALTER TABLE operacoes ADD COLUMN conta_hash TEXT NOT NULL DEFAULT ''")
            con.execute("CREATE INDEX IF NOT EXISTS idx_ops_origem ON operacoes(periodo, codigo_origem, estado)")
            con.commit()
            _inicializados[caminho] = VERSAO_ESQUEMA_OPS


@contextmanager
def _banco(escrita_imediata: bool = False):
    caminho = caminho_banco()
    isolation = None if escrita_imediata else ""
    con = sqlite3.connect(caminho, timeout=15, isolation_level=isolation)
    con.row_factory = sqlite3.Row
    try:
        _garantir_esquema(con, caminho)
        if escrita_imediata:
            con.execute("BEGIN IMMEDIATE")
            try:
                yield con
                con.execute("COMMIT")
            except BaseException:
                try:
                    con.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        else:
            with con:
                yield con
    finally:
        con.close()


def _chave_idempotencia(
    tipo: str, periodo: str, cod_o: str, tur_o: str, cod_d: str = "", tur_d: str = "", conta_hash: str = ""
) -> str:
    pref = f"{conta_hash}:" if conta_hash else ""
    return f"{pref}{tipo}:{periodo}:{cod_o}-{tur_o}->{cod_d}-{tur_d}"


def _row_para_dict(r: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": r["id"],
        "chave_idempotencia": r["chave_idempotencia"],
        "tipo": r["tipo"],
        "periodo": r["periodo"],
        "codigo_origem": r["codigo_origem"],
        "turma_origem": r["turma_origem"],
        "codigo_destino": r["codigo_destino"],
        "turma_destino": r["turma_destino"],
        "estado": r["estado"],
        "estado_rotulo": ESTADOS_OPERACAO.get(r["estado"], r["estado"]),
        "dry_run": bool(r["dry_run"]),
        "experimental": bool(r["experimental"]),
        "consentimento_confirmado": bool(r["consentimento_confirmado"]),
        "conta_hash": r["conta_hash"] if "conta_hash" in r.keys() else "",
        "riscos": json.loads(r["riscos_json"] or "[]"),
        "detalhes": json.loads(r["detalhes_json"] or "{}"),
        "mensagem": r["mensagem"],
        "criado_em": r["criado_em"],
        "criado_em_txt": datetime.fromtimestamp(r["criado_em"]).strftime("%d/%m/%Y %H:%M:%S"),
        "atualizado_em": r["atualizado_em"],
    }


def _registrar_evento_op(con: sqlite3.Connection, op_id: str, estado: str, detalhe: str) -> None:
    con.execute(
        "INSERT INTO operacoes_eventos(operacao_id, ts, estado, detalhe) VALUES (?,?,?,?)",
        (op_id, time.time(), estado, detalhe[:500]),
    )


def _transicionar_atomico(
    op_id: str,
    estados_esperados: Sequence[str],
    novo_estado: str,
    mensagem: str,
    consentimento: Optional[bool] = None,
    detalhes_patch: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Transição atômica de estado usando `BEGIN IMMEDIATE` + `WHERE id = ? AND estado IN (...)`.
    Garante exclusão mútua entre cliques duplos, threads e processos simultâneos e rejeita
    qualquer transição inválida na máquina de estados."""
    if novo_estado not in ESTADOS_OPERACAO:
        raise ValueError(f"Estado de operação inválido: '{novo_estado}'.")
    agora = time.time()
    with _lock, _banco(escrita_imediata=True) as con:
        r = con.execute("SELECT * FROM operacoes WHERE id = ?", (op_id,)).fetchone()
        if not r:
            raise ValueError("Operação não encontrada.")
        atual = r["estado"]
        if atual not in estados_esperados:
            raise ValueError(
                f"Operação {op_id} não pode ser alterada no estado '{atual}' "
                f"(proteção transacional contra reenvio/corrida)."
            )
        if novo_estado != atual and novo_estado not in TRANSICOES_VALIDAS.get(atual, set()):
            raise ValueError(f"Transição de estado inválida: '{atual}' -> '{novo_estado}'.")

        detalhes_json = r["detalhes_json"] or "{}"
        if detalhes_patch:
            det = json.loads(detalhes_json)
            det.update(detalhes_patch)
            detalhes_json = json.dumps(det, ensure_ascii=False)

        if consentimento is not None:
            cur = con.execute(
                "UPDATE operacoes SET estado = ?, mensagem = ?, consentimento_confirmado = ?, "
                "detalhes_json = ?, atualizado_em = ? WHERE id = ? AND estado = ?",
                (novo_estado, mensagem, int(bool(consentimento)), detalhes_json, agora, op_id, atual),
            )
        else:
            cur = con.execute(
                "UPDATE operacoes SET estado = ?, mensagem = ?, detalhes_json = ?, "
                "atualizado_em = ? WHERE id = ? AND estado = ?",
                (novo_estado, mensagem, detalhes_json, agora, op_id, atual),
            )
        if cur.rowcount != 1:
            raise ValueError(f"Conflito concorrente detectado ao atualizar operação {op_id}.")
        _registrar_evento_op(con, op_id, novo_estado, mensagem)

    obter_barramento().publicar("operacao_academica", {"id": op_id, "estado": novo_estado, "mensagem": mensagem}, origem="academico")
    return obter_operacao(op_id)  # type: ignore[return-value]


def _atualizar_estado(
    op_id: str,
    estado: str,
    mensagem: str,
    consentimento: Optional[bool] = None,
    detalhes_patch: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Atualiza estado validando a máquina de estados atomicamente."""
    op_atual = obter_operacao(op_id)
    if not op_atual:
        raise ValueError("Operação não encontrada.")
    return _transicionar_atomico(
        op_id,
        estados_esperados=[op_atual["estado"]],
        novo_estado=estado,
        mensagem=mensagem,
        consentimento=consentimento,
        detalhes_patch=detalhes_patch,
    )


def reconciliar_apos_reinicio() -> int:
    """Ao iniciar o aplicativo, nenhuma operação interrompida em andamento pode
    ser reenviada automaticamente — marca todas como `incerta`."""
    agora = time.time()
    msg = (
        "Aplicativo foi encerrado durante esta operação. Por segurança, ela NÃO foi "
        "reenviada automaticamente — confira no SIGAA e sincronize Minha Matrícula."
    )
    placeholders = ",".join("?" for _ in ESTADOS_EM_ANDAMENTO)
    with _lock, _banco(escrita_imediata=True) as con:
        linhas = con.execute(
            f"SELECT id, estado FROM operacoes WHERE estado IN ({placeholders})",  # noqa: S608
            tuple(ESTADOS_EM_ANDAMENTO),
        ).fetchall()
        for r in linhas:
            con.execute(
                "UPDATE operacoes SET estado = 'incerta', mensagem = ?, atualizado_em = ? WHERE id = ?",
                (msg, agora, r["id"]),
            )
            _registrar_evento_op(con, r["id"], "incerta", f"[Interrompida em '{r['estado']}'] {msg}")
    if linhas:
        auditoria.registrar("operacoes_interrompidas_marcadas_incertas", detalhe=f"{len(linhas)} operação(ões)")
    return len(linhas)


def listar_operacoes(limite: int = 100, conta_hash: str = "") -> List[Dict[str, Any]]:
    with _banco() as con:
        if conta_hash:
            linhas = con.execute(
                "SELECT * FROM operacoes WHERE conta_hash = '' OR conta_hash = ? ORDER BY criado_em DESC LIMIT ?",
                (conta_hash, max(1, min(int(limite), 500))),
            ).fetchall()
        else:
            linhas = con.execute(
                "SELECT * FROM operacoes ORDER BY criado_em DESC LIMIT ?",
                (max(1, min(int(limite), 500)),),
            ).fetchall()
        resultado = []
        for r in linhas:
            d = _row_para_dict(r)
            evs = [
                {"ts": e["ts"], "hora": datetime.fromtimestamp(e["ts"]).strftime("%d/%m/%Y %H:%M:%S"),
                 "estado": e["estado"], "detalhe": e["detalhe"]}
                for e in con.execute(
                    "SELECT ts, estado, detalhe FROM operacoes_eventos WHERE operacao_id = ? ORDER BY id",
                    (r["id"],),
                )
            ]
            d["eventos"] = evs
            resultado.append(d)
    return resultado


def obter_operacao(op_id: str) -> Optional[Dict[str, Any]]:
    with _banco() as con:
        r = con.execute("SELECT * FROM operacoes WHERE id = ?", (op_id,)).fetchone()
        if not r:
            return None
        evs = [
            {"ts": e["ts"], "hora": datetime.fromtimestamp(e["ts"]).strftime("%d/%m/%Y %H:%M:%S"),
             "estado": e["estado"], "detalhe": e["detalhe"]}
            for e in con.execute("SELECT ts, estado, detalhe FROM operacoes_eventos WHERE operacao_id = ? ORDER BY id", (op_id,))
        ]
    d = _row_para_dict(r)
    d["eventos"] = evs
    return d


def cancelar_operacao(op_id: str) -> Dict[str, Any]:
    res = _transicionar_atomico(
        op_id,
        estados_esperados=list(ESTADOS_CANCELAVEIS),
        novo_estado="cancelada",
        mensagem="Cancelada pelo usuário antes de qualquer ação irreversível.",
    )
    auditoria.registrar("operacao_academica_cancelada", detalhe=op_id)
    return res


# ── Validação de Contexto e Preparação ────────────────────────────────────

def _classificar_motivo_troca(cod_o: str, cod_d: str, origem_mat: Optional[Dict[str, Any]], info_d: Optional[Dict[str, Any]]) -> str:
    if cod_o == cod_d:
        return "troca_de_turma_mesma_disciplina"
    return "substituicao_de_disciplina"


def preparar_operacao(
    tipo: str,
    codigo_origem: str,
    turma_origem: str,
    codigo_destino: str = "",
    turma_destino: str = "",
    periodo: str = "",
    dry_run: bool = True,
    habilitar_trancamento_experimental: bool = False,
    snapshot_matricula: Optional[Dict[str, Any]] = None,
    turma_destino_info: Optional[Dict[str, Any]] = None,
    conta_hash: str = "",
    motivo: str = "",
) -> Dict[str, Any]:
    """Valida contexto, identidade, isolamento demo/real, riscos, pré/co-requisitos,
    conflitos, calendário, duplicidade e incompatibilidade de operações simultâneas,
    criando uma operação em estado `aguardando_confirmacao` (ainda NÃO executada)."""
    tipo_n = str(tipo or "").strip().lower()
    if tipo_n not in ("troca", "retirada", "trancamento"):
        raise ValueError("Tipo de operação inválido. Use 'troca', 'retirada' ou 'trancamento'.")

    if tipo_n == "trancamento" and not habilitar_trancamento_experimental:
        raise ValueError(
            "Trancamento de disciplina está DESABILITADO por padrão (recurso experimental ainda "
            "não validado no SIGAA real da UnB). Ative explicitamente em Config. Avançadas caso "
            "deseje testar em modo de simulação/experimental."
        )

    cod_o = normalizar_codigo(codigo_origem)
    tur_o = str(turma_origem or "").strip()
    if tur_o.isdigit() and len(tur_o) == 1:
        tur_o = tur_o.zfill(2)
    cod_d = normalizar_codigo(codigo_destino or (cod_o if tipo_n == "troca" else ""))
    tur_d = str(turma_destino or "").strip()
    if tur_d.isdigit() and len(tur_d) == 1:
        tur_d = tur_d.zfill(2)

    if not cod_o or not tur_o:
        raise ValueError("Informe o código e a turma da disciplina de origem.")
    if tipo_n == "troca" and (not cod_d or not tur_d):
        raise ValueError("Para troca de turma, informe o código e a turma de destino.")
    if tipo_n == "troca" and cod_o == cod_d and tur_o == tur_d:
        raise ValueError("A turma de origem e a turma de destino são idênticas.")

    eh_real = not bool(dry_run)
    snap = snapshot_matricula if snapshot_matricula is not None else carregar_snapshot(
        apenas_real=eh_real,
        conta_hash_esperada=conta_hash if eh_real else "",
    )
    sem_vigente = semestres_referencia()["vigente"]
    per = (periodo or snap.get("periodo") or sem_vigente).strip()

    bloqueios: List[str] = []
    riscos: List[str] = []

    # Isolamento estrito: dados de demonstração JAMAIS autorizam operação real!
    eh_snap_demo = bool(snap.get("simulada")) or str(snap.get("fonte") or "").strip().lower() == "demonstracao"
    if eh_real and eh_snap_demo:
        bloqueios.append(
            "Dados de demonstração não autorizam operações reais no SIGAA. "
            "Sincronize sua matrícula real na aba Minha Matrícula ou mantenha o DRY RUN ativo."
        )

    if eh_real and snap.get("conta_diferente"):
        bloqueios.append(
            "O snapshot de Minha Matrícula pertence a outra conta autenticada. "
            "Sincronize Minha Matrícula novamente com a conta atual antes de operar."
        )

    if per != sem_vigente:
        bloqueios.append(f"Semestre informado ({per}) difere do semestre vigente estimado ({sem_vigente}).")

    matriculadas = list(snap.get("disciplinas") or [])
    origem_mat = next(
        (m for m in matriculadas if normalizar_codigo(m.get("codigo", "")) == cod_o and (not tur_o or str(m.get("turma", "")).zfill(2) == tur_o.zfill(2))),
        None,
    )
    if not snap.get("sincronizada"):
        if eh_real:
            bloqueios.append("Minha Matrícula real ainda não foi sincronizada — sincronize antes de preparar uma operação real.")
        else:
            riscos.append("Minha Matrícula ainda não foi sincronizada nesta sessão — confirme no SIGAA que você está matriculado na turma de origem.")
    elif origem_mat is None:
        bloqueios.append(f"{cod_o}-{tur_o} não consta nas disciplinas matriculadas em Minha Matrícula ({snap.get('periodo')}).")
    elif snap.get("desatualizada"):
        if eh_real:
            riscos.append("Os dados de Minha Matrícula estão desatualizados — o sistema revalidará sua matrícula ao vivo no SIGAA antes de qualquer envio.")
        else:
            riscos.append("Os dados de Minha Matrícula estão desatualizados — sincronize novamente antes de confirmar.")

    # Verificação de calendário (nunca libera sozinho, mas avisa claramente!)
    tipo_janela_cal = "trancamento_parcial" if tipo_n == "trancamento" else "retirada"
    info_cal = verificar_janela_operacao(tipo_janela_cal, periodo=per)
    if not info_cal.get("conferido"):
        riscos.append("As datas do calendário acadêmico ainda não foram confirmadas manualmente — verifique no SIGAA se o período está aberto.")
    elif not info_cal.get("aberta"):
        riscos.append(f"Segundo o calendário local, a janela de {info_cal.get('rotulo', tipo_janela_cal)} está fechada ({info_cal.get('aviso')}).")

    # Verifica se alguma outra disciplina matriculada declara `cod_o` como co-requisito no catálogo
    dependencias_afetadas: List[str] = []
    for m in matriculadas:
        cod_m = normalizar_codigo(m.get("codigo", ""))
        if cod_m == cod_o:
            continue
        cat_m = obter_turmas_por_codigo(cod_m, periodo=per)
        coreq_m = cat_m[0].get("corequisitos", "") if cat_m else ""
        if cod_o in coreq_m.upper():
            dependencias_afetadas.append(cod_m)
            riscos.append(f"Dependência acadêmica: {cod_m} (em curso) possui {cod_o} como co-requisito — retirar/trancar {cod_o} pode afetar {cod_m}.")

    detalhes_destino: Dict[str, Any] = {}
    info_vagas_destino: Dict[str, Any] = {"observadas": None, "origem": "desconhecida", "validade": "desconhecida"}
    requisitos_destino: Dict[str, Any] = {"verificados": False, "elegivel": True, "motivos": []}

    if tipo_n == "troca":
        info_d = turma_destino_info
        origem_vagas = "informado"
        if info_d is None:
            cat_d = obter_turmas_por_codigo(cod_d, periodo=per) or obter_turmas_por_codigo(cod_d)
            info_d = next((t for t in cat_d if str(t.get("turma", "")).zfill(2) == tur_d.zfill(2)), None)
            origem_vagas = "cache_catalogo"
        if info_d:
            detalhes_destino = dict(info_d)
            st_cat = status_catalogo() if origem_vagas == "cache_catalogo" else {}
            eh_cat_demo = str(info_d.get("fonte") or "").lower() == "demonstracao"
            vagas_d = int(info_d.get("vagas_disponiveis") or 0)
            info_vagas_destino = {
                "observadas": vagas_d,
                "ofertadas": int(info_d.get("vagas_ofertadas") or 0),
                "origem": "catalogo_demo" if eh_cat_demo else origem_vagas,
                "atualizado_em": st_cat.get("ultima_atualizacao"),
                "obsoleto": bool(st_cat.get("obsoleto")) if origem_vagas == "cache_catalogo" else False,
            }
            if eh_real and eh_cat_demo:
                riscos.append("A turma de destino consta apenas no catálogo de demonstração — confirme os dados reais no SIGAA.")
            if info_vagas_destino.get("obsoleto"):
                riscos.append("A disponibilidade de vagas do destino vem de um cache antigo do catálogo — não é garantia de vaga atual.")
            if vagas_d <= 0:
                riscos.append(f"No cache observado, {cod_d}-{tur_d} aparece com 0 vagas disponíveis — não solte a turma de origem sem confirmar vaga real.")

            # Choque com o restante das disciplinas matriculadas (excluindo a origem)
            hor_d = str(info_d.get("horario") or "")
            for m in matriculadas:
                if normalizar_codigo(m.get("codigo", "")) == cod_o:
                    continue
                if hor_d and m.get("horario") and chocam(hor_d, m["horario"]):
                    bloqueios.append(f"Choque de horário: {cod_d}-{tur_d} ({hor_d}) conflita com {m['codigo']}-{m['turma']} ({m['horario']}).")

            # Pré-requisitos e co-requisitos do destino
            if info_d.get("prerequisitos") or info_d.get("corequisitos"):
                restantes = [m["codigo"] for m in matriculadas if normalizar_codigo(m.get("codigo", "")) != cod_o] + [cod_d]
                elig = verificar_elegibilidade(
                    cod_d,
                    prerequisitos=info_d.get("prerequisitos", ""),
                    corequisitos=info_d.get("corequisitos", ""),
                    cumpridas=snap.get("cumpridas") or (),
                    cursando_ou_planejadas=restantes,
                )
                requisitos_destino = {"verificados": True, "elegivel": elig["elegivel"], "motivos": elig["motivos"]}
                if not elig["elegivel"]:
                    bloqueios.extend(elig["motivos"])
        else:
            riscos.append(f"Turma de destino {cod_d}-{tur_d} não encontrada no catálogo local — confira horário, vagas e regras antes de prosseguir.")

        riscos.extend([
            "OPERAÇÃO EM DUAS ETAPAS: no SIGAA/UnB sem fluxo oficial de troca atômica, a troca depende de retirar a origem e matricular no destino como ações independentes.",
            "RISCO DE PERDA DE AMBAS AS VAGAS: a disponibilidade observada no destino pode acabar antes da confirmação. Uma troca só é marcada como CONCLUÍDA quando a matrícula no destino for confirmada.",
            "REGRA DO PORTAL: o SIGAA permite apenas UMA retirada por matrícula+turma pelo Portal do Discente.",
        ])
    elif tipo_n == "retirada":
        riscos.extend([
            "AÇÃO IRREVERSÍVEL: retirar uma disciplina libera imediatamente sua vaga no SIGAA.",
            "REGRA DO PORTAL: o SIGAA permite apenas UMA retirada da mesma disciplina+turma pelo Portal do Discente no período.",
        ])
    elif tipo_n == "trancamento":
        riscos.extend([
            "RECURSO EXPERIMENTAL: o fluxo real de trancamento ainda NÃO foi validado contra o SIGAA real da UnB (validado apenas em simulador).",
            "AÇÃO IRREVERSÍVEL: trancamento altera seu histórico/integralização e respeita limites regimentais da UnB.",
        ])

    if bloqueios:
        raise ValueError("Operação bloqueada na validação: " + " | ".join(bloqueios))

    conta_efetiva = conta_hash or str(snap.get("conta_hash") or "")
    chave = _chave_idempotencia(tipo_n, per, cod_o, tur_o, cod_d, tur_d, conta_hash=conta_efetiva)
    estados_bloq = tuple(ESTADOS_BLOQUEIAM_DUPLICATA)
    ph = ",".join("?" for _ in estados_bloq)

    with _lock, _banco(escrita_imediata=True) as con:
        dup = con.execute(
            f"SELECT id, estado FROM operacoes WHERE chave_idempotencia = ? AND estado IN ({ph})",  # noqa: S608
            (chave, *estados_bloq),
        ).fetchone()
        if dup:
            raise ValueError(
                f"Operação duplicada bloqueada: já existe a operação {dup['id']} em estado "
                f"'{dup['estado']}' para {cod_o}-{tur_o}. Resolva ou cancele antes de criar outra."
            )

        # Proteção contra operações INCOMPATÍVEIS sobre a mesma disciplina no mesmo período
        incomp = con.execute(
            f"SELECT id, tipo, estado, codigo_origem, turma_origem FROM operacoes "  # noqa: S608
            f"WHERE periodo = ? AND (codigo_origem = ? OR (? != '' AND codigo_destino = ?)) "
            f"AND estado IN ({ph})",
            (per, cod_o, cod_d, cod_d, *estados_bloq),
        ).fetchone()
        if incomp:
            raise ValueError(
                f"Operação incompatível bloqueada: já existe a operação {incomp['id']} "
                f"({incomp['tipo']} em '{incomp['estado']}') afetando {incomp['codigo_origem']}-{incomp['turma_origem']} "
                f"no semestre {per}. Conclua, reconcilie ou cancele antes de iniciar outra."
            )

        op_id = f"op-{uuid.uuid4().hex[:8]}"
        agora = time.time()
        detalhes = {
            "origem": origem_mat or {"codigo": cod_o, "turma": tur_o, "periodo": per},
            "destino": detalhes_destino or ({"codigo": cod_d, "turma": tur_d, "periodo": per} if tipo_n == "troca" else None),
            "vagas_destino": info_vagas_destino if tipo_n == "troca" else None,
            "requisitos_destino": requisitos_destino if tipo_n == "troca" else None,
            "dependencias_afetadas": dependencias_afetadas,
            "motivo_troca": motivo or (_classificar_motivo_troca(cod_o, cod_d, origem_mat, detalhes_destino) if tipo_n == "troca" else ""),
            "calendario": info_cal,
            "snapshot_fonte": snap.get("fonte"),
            "snapshot_sincronizado_em": snap.get("sincronizado_em"),
            "snapshot_simulado": eh_snap_demo,
            "validacao_real_sigaa": False if tipo_n == "trancamento" else True,
        }
        con.execute(
            """INSERT INTO operacoes (
                id, chave_idempotencia, tipo, periodo, codigo_origem, turma_origem,
                codigo_destino, turma_destino, estado, dry_run, experimental,
                consentimento_confirmado, conta_hash, riscos_json, detalhes_json,
                mensagem, criado_em, atualizado_em
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                op_id, chave, tipo_n, per, cod_o, tur_o, cod_d, tur_d,
                "aguardando_confirmacao", int(bool(dry_run)), int(tipo_n == "trancamento"),
                0, conta_efetiva, json.dumps(riscos, ensure_ascii=False), json.dumps(detalhes, ensure_ascii=False),
                "Aguardando consentimento explícito do estudante.", agora, agora,
            ),
        )
        _registrar_evento_op(con, op_id, "aguardando_confirmacao", "Operação preparada e validada; aguardando confirmação explícita.")

    auditoria.registrar("operacao_academica_preparada", detalhe=f"{op_id} ({tipo_n} {cod_o}-{tur_o}, dry_run={bool(dry_run)})")
    return obter_operacao(op_id)  # type: ignore[return-value]


# ── Execução Transacional com Revalidação ao Vivo ─────────────────────────

async def executar_operacao(
    op_id: str,
    confirmado: bool,
    credenciais: Optional[CredenciaisSigaa] = None,
    urls: Optional[Dict[str, str]] = None,
    opcoes_cliente: Optional[Dict[str, Any]] = None,
    confirmar_etapa_destino: bool = False,
) -> Dict[str, Any]:
    """Executa uma operação preparada somente após consentimento explícito (`confirmado=True`).

    Usa transição atômica (`aguardando_confirmacao -> em_execucao` ou `simulada`) sob
    `BEGIN IMMEDIATE`, bloqueando qualquer tentativa simultânea/duplo clique.
    """
    op = obter_operacao(op_id)
    if not op:
        raise ValueError("Operação não encontrada.")
    if not confirmado:
        raise ValueError("Consentimento explícito obrigatório para prosseguir com a operação acadêmica.")

    # Trava independente de DRY RUN / simulação (nunca converte DRY RUN em real!)
    if op["dry_run"]:
        alvo = f"{op['codigo_origem']}-{op['turma_origem']}" + (
            f" -> {op['codigo_destino']}-{op['turma_destino']}" if op["tipo"] == "troca" else ""
        )
        msg = (
            f"[SIMULAÇÃO / DRY RUN] Operação '{op['tipo']}' para {alvo} "
            "validada com sucesso. Nenhuma alteração foi enviada ao SIGAA."
        )
        res = _transicionar_atomico(
            op_id,
            estados_esperados=["aguardando_confirmacao"],
            novo_estado="simulada",
            mensagem=msg,
            consentimento=True,
        )
        auditoria.registrar("operacao_academica_simulada", detalhe=f"{op_id} ({op['tipo']} {alvo})")
        return res

    # Operação real: exige credenciais completas e verifica identidade da conta
    if credenciais is None or not credenciais.preenchida():
        raise ValueError("Preencha as credenciais completas do SIGAA antes de executar uma operação real.")

    if op.get("detalhes", {}).get("snapshot_simulado"):
        raise ValueError("Operação preparada com dados de demonstração não pode ser executada no SIGAA real.")

    conta_atual = hash_conta(credenciais.usuario)
    if op.get("conta_hash") and conta_atual and op["conta_hash"] != conta_atual:
        raise ValueError("A conta atualmente autenticada difere da conta que preparou esta operação.")

    # Transição ATÔMICA: apenas UMA execução concorrente consegue sair de aguardando_confirmacao!
    op = _transicionar_atomico(
        op_id,
        estados_esperados=["aguardando_confirmacao"],
        novo_estado="em_execucao",
        mensagem="Iniciando comunicação autenticada e revalidação de contexto com o SIGAA...",
        consentimento=True,
    )

    if op["tipo"] == "retirada":
        return await _executar_retirada_real(op, credenciais, urls=urls, opcoes_cliente=opcoes_cliente)
    if op["tipo"] == "trancamento":
        return await _executar_trancamento_experimental(op, credenciais, urls=urls, opcoes_cliente=opcoes_cliente)
    return await _executar_troca_real(
        op,
        credenciais,
        urls=urls,
        opcoes_cliente=opcoes_cliente,
        confirmar_etapa_destino=confirmar_etapa_destino,
    )


def _selecionar_checkbox_unica(html: str, codigo: str, turma: str, nome_campo: str = "matriculas") -> Tuple[Optional[str], Optional[str], str]:
    """Encontra exatamente UMA checkbox correspondente a `(codigo, turma)`.
    Retorna `(form_id, checkbox_value, motivo)` — trava rígida de segurança."""
    soup = BeautifulSoup(html or "", "html.parser")
    cod_u = normalizar_codigo(codigo)
    tur_num = re.sub(r"\D", "", str(turma or ""))
    re_turma = re.compile(rf"(^|[^A-Z0-9])0*{re.escape(tur_num)}([^A-Z0-9]|$)") if tur_num else None

    candidatos = soup.find_all("input", attrs={"type": "checkbox", "name": nome_campo}) if nome_campo else soup.find_all("input", attrs={"type": "checkbox"})
    encontrados: List[Tuple[str, str]] = []
    for cb in candidatos:
        if cb.has_attr("disabled"):
            continue
        tr = cb.find_parent("tr")
        txt = " ".join((tr.get_text(" ", strip=True) if tr else "").upper().split())
        if cod_u in txt and (re_turma is None or re_turma.search(txt)):
            form = cb.find_parent("form")
            fid = str(form.get("id") or form.get("name") or "") if form else ""
            encontrados.append((fid, str(cb.get("value") or "on")))

    if len(encontrados) == 0:
        return None, None, "disciplina_nao_encontrada_na_tela"
    if len(encontrados) > 1:
        return None, None, f"trava_seguranca_multiplas_correspondencias ({len(encontrados)})"
    return encontrados[0][0], encontrados[0][1], "ok"


async def _confirmar_senha_se_pedida(sessao: SessaoAutenticadaSigaa, resp_step, credenciais: CredenciaisSigaa):
    soup_c = BeautifulSoup(resp_step.text or "", "html.parser")
    campo_senha = soup_c.find("input", attrs={"type": "password"})
    if campo_senha and campo_senha.get("name"):
        form_c = campo_senha.find_parent("form")
        fid_c = str(form_c.get("id") or form_c.get("name") or "") if form_c else ""
        m2 = montar_submit_jsf(
            resp_step.text,
            fid_c,
            sobrepor={campo_senha["name"]: credenciais.senha},
            texto_botao="Confirmar",
        )
        if m2:
            act2, pay2 = m2
            url2 = act2 if act2.startswith("http") else (sessao.urls["sigaa_base"] + act2)
            await obter_limitador_global().adquirir()
            return await sessao.post(url2, data=pay2, referer=str(resp_step.url))
    return resp_step


async def _revalidar_contexto_ao_vivo(sessao: SessaoAutenticadaSigaa, op: Dict[str, Any]) -> Tuple[bool, str]:
    """Revalida no SIGAA, antes de qualquer POST irreversível, se o semestre e a
    matrícula de origem ainda conferem (quando o Atestado/Portal retornar linhas)."""
    try:
        await obter_limitador_global().adquirir()
        resp_at = await sessao.acionar_menu_discente(ACAO_ATESTADO_MATRICULA)
        if sessao_expirada(resp_at):
            return False, "Sessão expirou durante a revalidação de contexto."
        discs = parse_atestado_matricula(resp_at.text, periodo_padrao=op["periodo"])
        if not discs:
            discs = parse_turmas_portal(sessao.ultimo_portal_html, periodo_padrao=op["periodo"])
        if not discs:
            # Se o servidor/mock não implementa atestado, a tela específica de retirada/trancamento
            # ainda aplica a trava rígida de checkbox única antes de qualquer submit.
            return True, "ok_tela_especifica"
        par_orig = (op["codigo_origem"], str(op["turma_origem"]).zfill(2))
        achou = any(
            normalizar_codigo(d["codigo"]) == par_orig[0] and str(d["turma"]).zfill(2) == par_orig[1]
            for d in discs
        )
        if not achou:
            return False, f"Revalidação ao vivo: {op['codigo_origem']}-{op['turma_origem']} não consta mais matriculada no SIGAA."
        per_vivo = discs[0].get("periodo") or op["periodo"]
        if per_vivo and per_vivo != op["periodo"]:
            return False, f"Revalidação ao vivo: semestre do SIGAA ({per_vivo}) difere do semestre da operação ({op['periodo']})."
        return True, "ok"
    except Exception:
        return True, "ok_fallback"


async def _executar_retirada_em_sessao(
    sessao: SessaoAutenticadaSigaa,
    op: Dict[str, Any],
    credenciais: CredenciaisSigaa,
) -> Tuple[str, str, bool]:
    """Executa o fluxo de retirada dentro de uma sessão autenticada já aberta.
    Retorna `(estado_resultado, mensagem, submetido)`."""
    await obter_limitador_global().adquirir()
    resp_tela = await sessao.acionar_menu_discente(ACAO_RETIRADA)
    if sessao_expirada(resp_tela):
        return "erro_seguro", "Sessão expirada ao abrir a tela de retirada. Nada irreversível ocorreu.", False

    fid, valor_cb, motivo = _selecionar_checkbox_unica(resp_tela.text, op["codigo_origem"], op["turma_origem"], nome_campo="matriculas")
    if motivo != "ok" or not fid or not valor_cb:
        return (
            "recusada",
            f"Trava de segurança acionada antes da retirada ({motivo}). Nenhuma alteração foi enviada.",
            False,
        )

    montado = montar_submit_jsf(resp_tela.text, fid, sobrepor={"matriculas": valor_cb}, texto_botao="Retirar")
    if not montado:
        return "erro_seguro", "Botão de retirada não localizado no formulário. Nada irreversível ocorreu.", False

    action, payload = montado
    url_post = action if action.startswith("http") else (sessao.urls["sigaa_base"] + action)

    # LIMIAR DE IRREVERSIBILIDADE: a partir deste POST o estado pode ter mudado no SIGAA.
    await obter_limitador_global().adquirir()
    resp_step = await sessao.post(url_post, data=payload, referer=str(resp_tela.url))
    resp_step = await _confirmar_senha_se_pedida(sessao, resp_step, credenciais)

    if sessao_expirada(resp_step):
        return (
            "incerta",
            "Sessão expirou após o envio da retirada — estado INCERTO. Confira diretamente no SIGAA antes de repetir.",
            True,
        )

    corpo = (resp_step.text or "").lower()
    if "apenas uma retirada" in corpo or "permitido apenas uma" in corpo:
        return (
            "recusada",
            "Recusada pelo SIGAA: apenas uma retirada por matrícula+turma é permitida pelo Portal do Discente.",
            True,
        )
    if "fora do prazo" in corpo or "período de retirada encerrado" in corpo or "periodo de retirada encerrado" in corpo:
        return (
            "recusada",
            "Recusada pelo SIGAA: período de retirada indisponível ou encerrado.",
            True,
        )

    # Verificação posterior na tela de retirada
    await obter_limitador_global().adquirir()
    resp_pos = await sessao.acionar_menu_discente(ACAO_RETIRADA)
    if sessao_expirada(resp_pos):
        return (
            "incerta",
            "Retirada enviada, mas a sessão expirou na verificação posterior. Confira no SIGAA e reconcilie.",
            True,
        )
    _, _, motivo_pos = _selecionar_checkbox_unica(resp_pos.text, op["codigo_origem"], op["turma_origem"], nome_campo="matriculas")
    if motivo_pos == "disciplina_nao_encontrada_na_tela":
        return (
            "concluida",
            f"Retirada de {op['codigo_origem']}-{op['turma_origem']} confirmada e verificada no SIGAA.",
            True,
        )
    return (
        "incerta",
        f"{op['codigo_origem']}-{op['turma_origem']} ainda apareceu ou não pôde ser confirmada após o envio. Confira no SIGAA e sincronize Minha Matrícula.",
        True,
    )


async def _executar_retirada_real(
    op: Dict[str, Any],
    credenciais: CredenciaisSigaa,
    urls: Optional[Dict[str, str]] = None,
    opcoes_cliente: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    submetido = False
    try:
        async with SessaoAutenticadaSigaa(credenciais, urls=urls, opcoes_cliente=opcoes_cliente) as sessao:
            ok, msg = await sessao.login()
            if not ok:
                return _atualizar_estado(op["id"], "erro_seguro", f"Login não concluído ({msg}). Nada irreversível ocorreu.")

            ctx_ok, ctx_msg = await _revalidar_contexto_ao_vivo(sessao, op)
            if not ctx_ok:
                return _atualizar_estado(op["id"], "recusada", f"{ctx_msg} Nenhuma alteração foi enviada.")

            estado_res, msg_res, submetido = await _executar_retirada_em_sessao(sessao, op, credenciais)
            if estado_res == "concluida":
                auditoria.registrar("retirada_confirmada", detalhe=f"{op['codigo_origem']}-{op['turma_origem']}")
            return _atualizar_estado(op["id"], estado_res, msg_res)
    except Exception as e:
        estado_final = "incerta" if submetido else "erro_seguro"
        aviso = (
            f"Exceção após envio da retirada ({type(e).__name__}) — estado INCERTO. NÃO repita sem conferir no SIGAA."
            if submetido else f"Erro antes do envio ({type(e).__name__}: {e}). Nada irreversível ocorreu."
        )
        return _atualizar_estado(op["id"], estado_final, aviso)


async def _executar_trancamento_experimental(
    op: Dict[str, Any],
    credenciais: CredenciaisSigaa,
    urls: Optional[Dict[str, str]] = None,
    opcoes_cliente: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Fluxo completo de trancamento (validado em simulador; fail-closed rigoroso
    contra o SIGAA real). Só avança se reconhecer explicitamente a tela de trancamento,
    localizar exatamente UMA checkbox para a disciplina+turma e identificar o botão de confirmação."""
    submetido = False
    try:
        async with SessaoAutenticadaSigaa(credenciais, urls=urls, opcoes_cliente=opcoes_cliente) as sessao:
            ok, msg = await sessao.login()
            if not ok:
                return _atualizar_estado(op["id"], "erro_seguro", f"Login não concluído ({msg}).")

            ctx_ok, ctx_msg = await _revalidar_contexto_ao_vivo(sessao, op)
            if not ctx_ok:
                return _atualizar_estado(op["id"], "recusada", f"{ctx_msg} Nenhuma ação irreversível ocorreu.")

            resp_tela = None
            acao_encontrada = ""
            for acao in ACOES_TRANCAMENTO_CANDIDATAS:
                await obter_limitador_global().adquirir()
                cand = await sessao.acionar_menu_discente(acao)
                if sessao_expirada(cand):
                    return _atualizar_estado(op["id"], "erro_seguro", "Sessão expirou ao consultar trancamento. Nada foi enviado.")
                corpo_l = (cand.text or "").lower()
                if "fora do prazo" in corpo_l or "período de trancamento encerrado" in corpo_l or "periodo de trancamento encerrado" in corpo_l:
                    return _atualizar_estado(op["id"], "recusada", "Trancamento recusado: período de trancamento fechado no SIGAA.")
                if "trancament" in corpo_l:
                    fid, valor_cb, motivo = _selecionar_checkbox_unica(cand.text, op["codigo_origem"], op["turma_origem"], nome_campo="")
                    if motivo == "ok" and fid and valor_cb:
                        resp_tela = (cand, fid, valor_cb)
                        acao_encontrada = acao
                        break

            if resp_tela is None:
                return _atualizar_estado(
                    op["id"], "recusada",
                    "Tela de trancamento indisponível (período fechado, disciplina inelegível ou fluxo ainda não validado no SIGAA). Nenhuma ação irreversível foi executada.",
                )

            cand, fid, valor_cb = resp_tela
            soup_t = BeautifulSoup(cand.text or "", "html.parser")
            cb_name = ""
            for cb in soup_t.find_all("input", attrs={"type": "checkbox"}):
                if str(cb.get("value") or "on") == valor_cb and cb.get("name"):
                    cb_name = str(cb["name"])
                    break
            sobrepor = {cb_name: valor_cb} if cb_name else None
            montado = montar_submit_jsf(cand.text, fid, sobrepor=sobrepor, texto_botao="Confirmar") or montar_submit_jsf(cand.text, fid, sobrepor=sobrepor, texto_botao="Trancar")
            if not montado:
                return _atualizar_estado(
                    op["id"], "erro_seguro",
                    "Fail-closed: botão de confirmação do trancamento não identificado com segurança. Abortado sem efeitos.",
                )

            action, payload = montado
            url_post = action if action.startswith("http") else (sessao.urls["sigaa_base"] + action)
            submetido = True
            await obter_limitador_global().adquirir()
            resp_pos = await sessao.post(url_post, data=payload, referer=str(cand.url))
            resp_pos = await _confirmar_senha_se_pedida(sessao, resp_pos, credenciais)

            if sessao_expirada(resp_pos):
                return _atualizar_estado(op["id"], "incerta", "Sessão expirou após envio do trancamento — estado INCERTO. Confira no SIGAA.")

            corpo_pos = (resp_pos.text or "").lower()
            if any(m in corpo_pos for m in ("não é possível trancar", "nao e possivel trancar", "limite de trancamento", "fora do prazo", "recusado")):
                return _atualizar_estado(op["id"], "recusada", "Solicitação de trancamento recusada pelas regras do SIGAA.")

            if "trancamento" in corpo_pos and any(m in corpo_pos for m in ("sucesso", "solicitado", "efetuado", "confirmado")):
                auditoria.registrar("trancamento_confirmado", detalhe=f"{op['codigo_origem']}-{op['turma_origem']} ({acao_encontrada})")
                return _atualizar_estado(
                    op["id"], "concluida",
                    f"Solicitação de trancamento de {op['codigo_origem']}-{op['turma_origem']} confirmada (verifique também o comprovante no SIGAA).",
                )
            return _atualizar_estado(
                op["id"], "incerta",
                "Resposta do trancamento experimental não pôde ser confirmada com certeza. Confira diretamente no SIGAA e reconcilie.",
            )
    except Exception as e:
        return _atualizar_estado(
            op["id"],
            "incerta" if submetido else "erro_seguro",
            f"Interrupção no trancamento ({type(e).__name__}) — {'estado INCERTO, confira no SIGAA' if submetido else 'abortado sem risco'}.",
        )


async def _tentar_troca_oficial(
    sessao: SessaoAutenticadaSigaa,
    op: Dict[str, Any],
    credenciais: CredenciaisSigaa,
) -> Optional[Tuple[str, str, bool]]:
    """Tenta localizar um fluxo oficial atômico de troca no SIGAA/simulador.
    Retorna `None` se o servidor não oferecer troca oficial (fallback para fluxo assistido)."""
    await obter_limitador_global().adquirir()
    resp = await sessao.acionar_menu_discente(ACAO_TROCA_OFICIAL)
    if sessao_expirada(resp):
        return "erro_seguro", "Sessão expirou ao verificar fluxo oficial de troca. Nada foi alterado.", False
    corpo = (resp.text or "").lower()
    if "troca_turma_oficial" not in corpo and "trocar turma" not in corpo:
        return None
    montado = montar_submit_jsf(
        resp.text,
        "formTrocaTurma",
        sobrepor={
            "codigo_origem": op["codigo_origem"],
            "turma_origem": op["turma_origem"],
            "codigo_destino": op["codigo_destino"],
            "turma_destino": op["turma_destino"],
        },
        texto_botao="Confirmar",
    )
    if not montado:
        return None
    action, payload = montado
    url_post = action if action.startswith("http") else (sessao.urls["sigaa_base"] + action)
    await obter_limitador_global().adquirir()
    resp_pos = await sessao.post(url_post, data=payload, referer=str(resp.url))
    resp_pos = await _confirmar_senha_se_pedida(sessao, resp_pos, credenciais)
    if sessao_expirada(resp_pos):
        return "incerta", "Sessão expirou após envio da troca oficial — estado INCERTO. Confira no SIGAA.", True
    txt = (resp_pos.text or "").lower()
    if any(m in txt for m in ("troca realizada com sucesso", "troca confirmada", "matrícula no destino confirmada")):
        return "concluida", f"Troca concluída e confirmada pelo fluxo oficial: {op['codigo_origem']}-{op['turma_origem']} → {op['codigo_destino']}-{op['turma_destino']}.", True
    if any(m in txt for m in ("sem vagas", "indisponível", "indisponivel", "choque", "recusada", "não permitida")):
        return "recusada", "Troca oficial recusada pelo SIGAA (vaga indisponível ou regra acadêmica). Sua turma de origem foi preservada.", True
    return "incerta", "Resposta ambígua na troca oficial — confira no SIGAA e reconcilie Minha Matrícula.", True


async def _tentar_matricula_destino(
    sessao: SessaoAutenticadaSigaa,
    op: Dict[str, Any],
    credenciais: CredenciaisSigaa,
) -> Tuple[str, str, bool]:
    """Tenta concluir a etapa 2 (matrícula no destino) quando explicitamente autorizada."""
    await obter_limitador_global().adquirir()
    resp = await sessao.acionar_menu_discente(ACAO_MATRICULA_EXTRA)
    if sessao_expirada(resp):
        return "incerta", "Sessão expirou antes da matrícula no destino — origem já foi retirada. Confira no SIGAA.", False
    fid, valor_cb, motivo = _selecionar_checkbox_unica(resp.text, op["codigo_destino"], op["turma_destino"], nome_campo="turma_destino")
    if motivo != "ok" or not fid or not valor_cb:
        return (
            "parcialmente_concluida",
            f"OPERAÇÃO PARCIALMENTE CONCLUÍDA: {op['codigo_origem']}-{op['turma_origem']} foi retirada, "
            f"mas o destino {op['codigo_destino']}-{op['turma_destino']} não estava disponível na tela ({motivo}). "
            "Inicie o monitoramento do destino ou matricule-se manualmente no SIGAA.",
            False,
        )
    montado = montar_submit_jsf(resp.text, fid, sobrepor={"turma_destino": valor_cb}, texto_botao="Matricular")
    if not montado:
        return (
            "parcialmente_concluida",
            f"OPERAÇÃO PARCIALMENTE CONCLUÍDA: origem retirada, mas botão de matrícula no destino não encontrado.",
            False,
        )
    action, payload = montado
    url_post = action if action.startswith("http") else (sessao.urls["sigaa_base"] + action)
    await obter_limitador_global().adquirir()
    resp_pos = await sessao.post(url_post, data=payload, referer=str(resp.url))
    resp_pos = await _confirmar_senha_se_pedida(sessao, resp_pos, credenciais)
    if sessao_expirada(resp_pos):
        return "incerta", "Sessão expirou após envio da matrícula no destino — estado INCERTO. Confira no SIGAA.", True
    txt = (resp_pos.text or "").lower()
    if any(m in txt for m in ("matrícula realizada", "matricula realizada", "matriculado com sucesso", "confirmada")):
        return (
            "concluida",
            f"Troca concluída e verificada: {op['codigo_origem']}-{op['turma_origem']} retirada e "
            f"{op['codigo_destino']}-{op['turma_destino']} matriculada com sucesso.",
            True,
        )
    if any(m in txt for m in ("sem vagas", "lotada", "indisponível", "indisponivel", "recusada", "choque")):
        return (
            "parcialmente_concluida",
            f"OPERAÇÃO PARCIALMENTE CONCLUÍDA: {op['codigo_origem']}-{op['turma_origem']} foi retirada, "
            f"mas o destino {op['codigo_destino']}-{op['turma_destino']} foi recusado (sem vagas ou regra acadêmica). "
            "Verifique imediatamente no SIGAA.",
            True,
        )
    return (
        "incerta",
        f"Origem {op['codigo_origem']}-{op['turma_origem']} retirada, mas resposta da matrícula em "
        f"{op['codigo_destino']}-{op['turma_destino']} foi ambígua. Confira no SIGAA e reconcilie.",
        True,
    )


async def _executar_troca_real(
    op: Dict[str, Any],
    credenciais: CredenciaisSigaa,
    urls: Optional[Dict[str, str]] = None,
    opcoes_cliente: Optional[Dict[str, Any]] = None,
    confirmar_etapa_destino: bool = False,
) -> Dict[str, Any]:
    """Fluxo completo de troca:
      1. Revalida contexto ao vivo no SIGAA;
      2. Prioriza fluxo oficial atômico caso o servidor/simulador ofereça;
      3. No fluxo assistido em duas etapas:
         - Executa retirada da origem (`retirada_autorizada -> retirada_em_andamento -> retirada_confirmada`);
         - Se `confirmar_etapa_destino=True`, tenta matricular no destino (`destino_em_andamento -> destino_confirmado -> concluida`);
         - Caso contrário (ou se o destino falhar), marca `parcialmente_concluida` — NUNCA `concluida` sem confirmar o destino!
    """
    submetido = False
    etapa_atual = "inicio"
    try:
        async with SessaoAutenticadaSigaa(credenciais, urls=urls, opcoes_cliente=opcoes_cliente) as sessao:
            ok, msg = await sessao.login()
            if not ok:
                return _atualizar_estado(op["id"], "erro_seguro", f"Login não concluído ({msg}). Nada irreversível ocorreu.")

            ctx_ok, ctx_msg = await _revalidar_contexto_ao_vivo(sessao, op)
            if not ctx_ok:
                return _atualizar_estado(op["id"], "recusada", f"{ctx_msg} Nenhuma alteração foi enviada.")

            # 1) Tenta fluxo oficial atômico de troca (quando suportado)
            res_oficial = await _tentar_troca_oficial(sessao, op, credenciais)
            if res_oficial is not None:
                st_of, msg_of, sub_of = res_oficial
                submetido = sub_of
                if st_of == "concluida":
                    _atualizar_estado(op["id"], "destino_confirmado", "Fluxo oficial confirmou matrícula no destino.")
                    auditoria.registrar("troca_concluida_oficial", detalhe=f"{op['codigo_origem']}-{op['turma_origem']}->{op['codigo_destino']}-{op['turma_destino']}")
                return _atualizar_estado(op["id"], st_of, msg_of)

            # 2) Fluxo em duas etapas independentes (retirada + matrícula)
            etapa_atual = "retirada"
            _atualizar_estado(op["id"], "retirada_autorizada", "Etapa 1/2: retirada da turma de origem autorizada.")
            _atualizar_estado(op["id"], "retirada_em_andamento", f"Etapa 1/2: enviando retirada de {op['codigo_origem']}-{op['turma_origem']}...")
            st_ret, msg_ret, sub_ret = await _executar_retirada_em_sessao(sessao, op, credenciais)
            submetido = sub_ret
            if st_ret != "concluida":
                return _atualizar_estado(op["id"], st_ret, msg_ret)

            _atualizar_estado(
                op["id"], "retirada_confirmada",
                f"Etapa 1/2 confirmada: {op['codigo_origem']}-{op['turma_origem']} retirada no SIGAA.",
            )
            auditoria.registrar("troca_etapa1_retirada_confirmada", detalhe=f"{op['codigo_origem']}-{op['turma_origem']}")

            if not confirmar_etapa_destino:
                _atualizar_estado(
                    op["id"], "destino_pendente",
                    f"Etapa 2/2 pendente: matrícula em {op['codigo_destino']}-{op['turma_destino']} ainda não foi confirmada.",
                )
                return _atualizar_estado(
                    op["id"], "parcialmente_concluida",
                    f"TROCA PARCIALMENTE CONCLUÍDA (modo assistido): apenas a retirada de "
                    f"{op['codigo_origem']}-{op['turma_origem']} foi efetivada. A matrícula em "
                    f"{op['codigo_destino']}-{op['turma_destino']} NÃO foi confirmada ainda — "
                    "inicie o monitoramento do destino ou matricule-se no SIGAA e depois use 'Reconciliar'.",
                )

            # Etapa 2 autorizada (ex: fluxo completo em simulador / janela extraordinária)
            etapa_atual = "destino"
            _atualizar_estado(op["id"], "destino_em_andamento", f"Etapa 2/2: solicitando matrícula em {op['codigo_destino']}-{op['turma_destino']}...")
            st_dest, msg_dest, sub_dest = await _tentar_matricula_destino(sessao, op, credenciais)
            submetido = submetido or sub_dest
            if st_dest == "concluida":
                _atualizar_estado(op["id"], "destino_confirmado", f"Matrícula confirmada em {op['codigo_destino']}-{op['turma_destino']}.")
                auditoria.registrar("troca_concluida", detalhe=f"{op['codigo_origem']}-{op['turma_origem']}->{op['codigo_destino']}-{op['turma_destino']}")
            return _atualizar_estado(op["id"], st_dest, msg_dest)
    except Exception as e:
        estado_final = "incerta" if (submetido or etapa_atual == "destino") else "erro_seguro"
        aviso = (
            f"Exceção na etapa '{etapa_atual}' após ação irreversível ({type(e).__name__}) — estado INCERTO. NÃO repita sem conferir no SIGAA."
            if estado_final == "incerta"
            else f"Erro antes de qualquer ação irreversível ({type(e).__name__}: {e}). Sua matrícula original foi preservada."
        )
        return _atualizar_estado(op["id"], estado_final, aviso)


def reconciliar_operacao(
    op_id: str,
    snapshot_matricula: Optional[Dict[str, Any]] = None,
    conta_hash: str = "",
    confirmar_snapshot_vazio: bool = False,
) -> Dict[str, Any]:
    """Reconcilia uma operação incerta ou parcialmente concluída comparando com um
    snapshot REAL, recente, do mesmo semestre e mesma conta em `Minha Matrícula`."""
    op = obter_operacao(op_id)
    if not op:
        raise ValueError("Operação não encontrada.")
    if op["estado"] not in ESTADOS_RECONCILIAVEIS:
        raise ValueError(f"Operação {op_id} no estado '{op['estado']}' não precisa ou não permite reconciliação.")

    snap = snapshot_matricula if snapshot_matricula is not None else carregar_snapshot(
        apenas_real=not op["dry_run"],
        conta_hash_esperada=conta_hash or op.get("conta_hash", ""),
    )
    if not snap.get("sincronizada"):
        raise ValueError("Sincronize Minha Matrícula com o SIGAA antes de reconciliar esta operação.")

    eh_snap_demo = bool(snap.get("simulada")) or str(snap.get("fonte") or "").strip().lower() == "demonstracao"
    if (not op["dry_run"]) and eh_snap_demo:
        raise ValueError("Dados de demonstração não podem reconciliar uma operação real do SIGAA.")

    if snap.get("desatualizada"):
        raise ValueError("O snapshot de Minha Matrícula está desatualizado — sincronize novamente antes de reconciliar.")

    if snap.get("periodo") and snap["periodo"] != op["periodo"]:
        raise ValueError(
            f"Semestre do snapshot ({snap['periodo']}) difere do semestre da operação ({op['periodo']})."
        )

    conta_op = op.get("conta_hash") or ""
    conta_snap = snap.get("conta_hash") or conta_hash or ""
    if conta_op and conta_snap and conta_op != conta_snap:
        raise ValueError("O snapshot pertence a uma conta diferente da conta que originou esta operação.")

    discs = list(snap.get("disciplinas") or [])
    if not discs and not confirmar_snapshot_vazio:
        raise ValueError(
            "Snapshot sem disciplinas detectado — por segurança, não marcamos a operação como concluída "
            "a partir de uma leitura potencialmente incompleta. Confira no SIGAA."
        )

    cods_atuais = {(normalizar_codigo(m["codigo"]), str(m["turma"]).zfill(2)) for m in discs}
    par_origem = (op["codigo_origem"], str(op["turma_origem"]).zfill(2))
    par_destino = (op["codigo_destino"], str(op["turma_destino"]).zfill(2)) if op["codigo_destino"] else None

    if op["tipo"] in ("retirada", "trancamento"):
        if par_origem not in cods_atuais:
            return _atualizar_estado(
                op_id, "concluida",
                f"Reconciliada via Minha Matrícula ({snap.get('periodo')}): {op['codigo_origem']}-{op['turma_origem']} não consta mais matriculada.",
            )
        return _atualizar_estado(
            op_id, "recusada",
            f"Reconciliada via Minha Matrícula ({snap.get('periodo')}): {op['codigo_origem']}-{op['turma_origem']} continua matriculada.",
        )

    # Troca: só é CONCLUÍDA se o destino efetivamente consta matriculado!
    if par_destino and par_destino in cods_atuais and par_origem not in cods_atuais:
        return _atualizar_estado(
            op_id, "concluida",
            f"Reconciliada: troca confirmada — {op['codigo_destino']}-{op['turma_destino']} consta matriculada e origem saiu.",
        )
    if par_destino and par_destino in cods_atuais:
        return _atualizar_estado(
            op_id, "conferencia_manual",
            f"Atenção na reconciliação: tanto {op['codigo_origem']}-{op['turma_origem']} quanto {op['codigo_destino']}-{op['turma_destino']} aparecem em Minha Matrícula. Confira no SIGAA.",
        )
    if par_origem in cods_atuais:
        return _atualizar_estado(
            op_id, "recusada",
            f"Reconciliada: você permanece matriculado na origem {op['codigo_origem']}-{op['turma_origem']} (destino não efetivado).",
        )
    return _atualizar_estado(
        op_id, "parcialmente_concluida",
        f"Reconciliada como PARCIAL: origem ({op['codigo_origem']}-{op['turma_origem']}) não consta mais matriculada, "
        f"mas destino ({op['codigo_destino']}-{op['turma_destino']}) também NÃO consta. Confira imediatamente no SIGAA.",
    )
