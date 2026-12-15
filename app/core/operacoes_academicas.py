"""
Gerenciamento avançado de matrículas com segurança transacional (SIGAA Sniper 7.0.0).

Suporta três operações acadêmicas sensíveis:
  - `troca`       : intenção de troca entre turma matriculada e turma desejada;
  - `retirada`    : retirada de disciplina matriculada (fluxo HTTPX com trava rígida);
  - `trancamento` : trancamento de disciplina (EXPERIMENTAL — desabilitado por padrão
                    até validação completa no SIGAA real, com fail-closed rigoroso).

Garantias transacionais obrigatórias (seção 9.4):
  - Máquina de estados persistida em SQLite WAL (`data/operacoes_academicas.db`);
  - Proteção contra duplicação (chave de idempotência ativa/incerta);
  - Validação completa de contexto (semestre, matrícula, horários, pré/co-requisitos, calendário);
  - Confirmação explícita obrigatória + DRY RUN / simulação padrão;
  - Limiar de irreversibilidade: falha após submissão final -> `incerta` (nunca reenvia!);
  - Ao reiniciar o app, operações interrompidas em `em_execucao` viram `incerta`,
    jamais sendo reexecutadas automaticamente;
  - Reconciliação posterior contra `Minha Matrícula` + trilha completa em `auditoria.jsonl`.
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
from typing import Any, Dict, List, Optional, Sequence, Tuple

from bs4 import BeautifulSoup

from app.core import auditoria
from app.core.calendario import verificar_janela_operacao
from app.core.catalogo import obter_turmas_por_codigo, semestres_referencia
from app.core.credentials import CredenciaisSigaa
from app.core.eventos import obter_barramento
from app.core.horarios import chocam, humano as horario_humano
from app.core.minha_matricula import carregar_snapshot
from app.core.requisitos import normalizar_codigo, verificar_elegibilidade
from app.core.sigaa_session import SessaoAutenticadaSigaa, montar_submit_jsf
from app.utils.paths import pasta_data

ARQUIVO_OPS = "operacoes_academicas.db"
VERSAO_ESQUEMA_OPS = 1

ACAO_RETIRADA = "menu_form_menu_discente_discente_menu:A]#{ retiradaMatricula.popularSolicitacao }"
ACOES_TRANCAMENTO_CANDIDATAS = (
    "menu_form_menu_discente_discente_menu:A]#{ trancamentoMatricula.iniciarTrancamento }",
    "menu_form_menu_discente_discente_menu:A]#{ trancamentoMatricula.popularSolicitacao }",
    "menu_form_menu_discente_discente_menu:A]#{ trancamentoDisciplina.iniciar }",
)

ESTADOS_OPERACAO = {
    "aguardando_confirmacao": "Aguardando confirmação explícita",
    "em_execucao": "Em execução",
    "concluida": "Concluída e verificada",
    "simulada": "Simulada (DRY RUN — nada alterado no SIGAA)",
    "recusada": "Recusada pelo SIGAA ou por validação",
    "cancelada": "Cancelada pelo usuário",
    "erro_seguro": "Abortada com segurança (antes de ação irreversível)",
    "incerta": "Resultado incerto — confira no SIGAA e reconcilie",
}

ESTADOS_BLOQUEIAM_DUPLICATA = {"aguardando_confirmacao", "em_execucao", "incerta"}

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
    riscos_json TEXT NOT NULL DEFAULT '[]',
    detalhes_json TEXT NOT NULL DEFAULT '{}',
    mensagem TEXT NOT NULL DEFAULT '',
    criado_em REAL NOT NULL,
    atualizado_em REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ops_estado ON operacoes(estado);
CREATE INDEX IF NOT EXISTS idx_ops_chave ON operacoes(chave_idempotencia);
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


@contextmanager
def _banco():
    caminho = caminho_banco()
    con = sqlite3.connect(caminho, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        if (not os.path.isfile(caminho)) or os.path.getsize(caminho) == 0 or _inicializados.get(caminho) != VERSAO_ESQUEMA_OPS:
            with _lock:
                con.execute("PRAGMA journal_mode=WAL")
                con.execute("PRAGMA synchronous=NORMAL")
                con.executescript(ESQUEMA_OPS)
                con.commit()
                _inicializados[caminho] = VERSAO_ESQUEMA_OPS
        with con:
            yield con
    finally:
        con.close()


def _chave_idempotencia(tipo: str, periodo: str, cod_o: str, tur_o: str, cod_d: str = "", tur_d: str = "") -> str:
    return f"{tipo}:{periodo}:{cod_o}-{tur_o}->{cod_d}-{tur_d}"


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


def reconciliar_apos_reinicio() -> int:
    """Ao iniciar o aplicativo, nenhuma operação interrompida em `em_execucao` pode
    ser reenviada automaticamente — marca todas como `incerta`."""
    agora = time.time()
    msg = (
        "Aplicativo foi encerrado durante esta operação. Por segurança, ela NÃO foi "
        "reenviada automaticamente — confira no SIGAA e sincronize Minha Matrícula."
    )
    with _lock, _banco() as con:
        linhas = con.execute("SELECT id FROM operacoes WHERE estado = 'em_execucao'").fetchall()
        for r in linhas:
            con.execute(
                "UPDATE operacoes SET estado = 'incerta', mensagem = ?, atualizado_em = ? WHERE id = ?",
                (msg, agora, r["id"]),
            )
            _registrar_evento_op(con, r["id"], "incerta", msg)
    if linhas:
        auditoria.registrar("operacoes_interrompidas_marcadas_incertas", detalhe=f"{len(linhas)} operação(ões)")
    return len(linhas)


def listar_operacoes(limite: int = 100) -> List[Dict[str, Any]]:
    with _banco() as con:
        linhas = con.execute(
            "SELECT * FROM operacoes ORDER BY criado_em DESC LIMIT ?",
            (max(1, min(int(limite), 500)),),
        ).fetchall()
    return [_row_para_dict(r) for r in linhas]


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
    with _lock, _banco() as con:
        r = con.execute("SELECT * FROM operacoes WHERE id = ?", (op_id,)).fetchone()
        if not r:
            raise ValueError("Operação não encontrada.")
        if r["estado"] != "aguardando_confirmacao":
            raise ValueError(f"Não é possível cancelar uma operação no estado '{r['estado']}'.")
        agora = time.time()
        con.execute(
            "UPDATE operacoes SET estado = 'cancelada', mensagem = 'Cancelada pelo usuário.', atualizado_em = ? WHERE id = ?",
            (agora, op_id),
        )
        _registrar_evento_op(con, op_id, "cancelada", "Cancelada pelo usuário antes da execução.")
    auditoria.registrar("operacao_academica_cancelada", detalhe=op_id)
    return obter_operacao(op_id)  # type: ignore[return-value]


# ── Validação de Contexto e Preparação ────────────────────────────────────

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
) -> Dict[str, Any]:
    """Valida contexto, riscos, pré/co-requisitos, conflitos, calendário e duplicidade,
    criando uma operação em estado `aguardando_confirmacao` (ainda NÃO executada!)."""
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

    snap = snapshot_matricula if snapshot_matricula is not None else carregar_snapshot()
    sem_vigente = semestres_referencia()["vigente"]
    per = (periodo or snap.get("periodo") or sem_vigente).strip()

    bloqueios: List[str] = []
    riscos: List[str] = []

    if per != sem_vigente:
        bloqueios.append(f"Semestre informado ({per}) difere do semestre vigente estimado ({sem_vigente}).")

    matriculadas = list(snap.get("disciplinas") or [])
    origem_mat = next(
        (m for m in matriculadas if normalizar_codigo(m.get("codigo", "")) == cod_o and (not tur_o or str(m.get("turma", "")).zfill(2) == tur_o.zfill(2))),
        None,
    )
    if not snap.get("sincronizada"):
        riscos.append("Minha Matrícula ainda não foi sincronizada nesta sessão — confirme no SIGAA que você está matriculado na turma de origem.")
    elif origem_mat is None:
        bloqueios.append(f"{cod_o}-{tur_o} não consta nas disciplinas matriculadas em Minha Matrícula ({snap.get('periodo')}).")
    elif snap.get("desatualizada"):
        riscos.append("Os dados de Minha Matrícula estão desatualizados — sincronize novamente antes de confirmar.")

    # Verificação de calendário (nunca libera sozinho, mas avisa claramente!)
    tipo_janela_cal = "trancamento_parcial" if tipo_n == "trancamento" else "retirada"
    info_cal = verificar_janela_operacao(tipo_janela_cal, periodo=per)
    if not info_cal.get("conferido"):
        riscos.append("As datas do calendário acadêmico ainda não foram confirmadas manualmente — verifique no SIGAA se o período está aberto.")
    elif not info_cal.get("aberta"):
        riscos.append(f"Segundo o calendário local, a janela de {info_cal.get('rotulo', tipo_janela_cal)} está fechada ({info_cal.get('aviso')}).")

    # Verifica se alguma outra disciplina matriculada declara `cod_o` como co-requisito no catálogo
    for m in matriculadas:
        cod_m = normalizar_codigo(m.get("codigo", ""))
        if cod_m == cod_o:
            continue
        cat_m = obter_turmas_por_codigo(cod_m, periodo=per)
        coreq_m = cat_m[0].get("corequisitos", "") if cat_m else ""
        if cod_o in coreq_m.upper():
            riscos.append(f"Dependência acadêmica: {cod_m} (em curso) possui {cod_o} como co-requisito — retirar/trancar {cod_o} pode afetar {cod_m}.")

    detalhes_destino: Dict[str, Any] = {}
    if tipo_n == "troca":
        info_d = turma_destino_info
        if info_d is None:
            cat_d = obter_turmas_por_codigo(cod_d, periodo=per) or obter_turmas_por_codigo(cod_d)
            info_d = next((t for t in cat_d if str(t.get("turma", "")).zfill(2) == tur_d.zfill(2)), None)
        if info_d:
            detalhes_destino = dict(info_d)
            vagas_d = int(info_d.get("vagas_disponiveis") or 0)
            if vagas_d <= 0:
                riscos.append(f"No cache do catálogo, {cod_d}-{tur_d} aparece com 0 vagas disponíveis — não solte a turma de origem sem confirmar vaga real.")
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
                if not elig["elegivel"]:
                    bloqueios.extend(elig["motivos"])
        else:
            riscos.append(f"Turma de destino {cod_d}-{tur_d} não encontrada no catálogo local — confira horário, vagas e regras antes de prosseguir.")

        riscos.extend([
            "OPERAÇÃO EM DUAS ETAPAS IRREVERSÍVEIS: o SIGAA/UnB na extraordinária geralmente exige retirar a turma de origem antes de matricular na turma de destino.",
            "RISCO DE PERDA DE AMBAS AS VAGAS: a vaga observada no destino pode ser ocupada por outro estudante entre a retirada e a matrícula. Uma eventual tentativa de reinscrição na origem NÃO tem garantia de sucesso.",
            "REGRA DO PORTAL: o SIGAA permite apenas UMA retirada por matrícula+turma pelo Portal do Discente.",
        ])
    elif tipo_n == "retirada":
        riscos.extend([
            "AÇÃO IRREVERSÍVEL: retirar uma disciplina libera imediatamente sua vaga no SIGAA.",
            "REGRA DO PORTAL: o SIGAA permite apenas UMA retirada da mesma disciplina+turma pelo Portal do Discente no período.",
        ])
    elif tipo_n == "trancamento":
        riscos.extend([
            "RECURSO EXPERIMENTAL: o fluxo automático de trancamento ainda NÃO foi validado contra o SIGAA real da UnB.",
            "AÇÃO IRREVERSÍVEL: trancamento altera seu histórico/integralização e respeita limites regimentais da UnB.",
        ])

    if bloqueios:
        raise ValueError("Operação bloqueada na validação: " + " | ".join(bloqueios))

    chave = _chave_idempotencia(tipo_n, per, cod_o, tur_o, cod_d, tur_d)
    with _lock, _banco() as con:
        dup = con.execute(
            "SELECT id, estado FROM operacoes WHERE chave_idempotencia = ? AND estado IN ('aguardando_confirmacao','em_execucao','incerta')",
            (chave,),
        ).fetchone()
        if dup:
            raise ValueError(
                f"Operação duplicada bloqueada: já existe a operação {dup['id']} em estado "
                f"'{dup['estado']}' para {cod_o}-{tur_o}. Resolva ou cancele antes de criar outra."
            )

        op_id = f"op-{uuid.uuid4().hex[:8]}"
        agora = time.time()
        detalhes = {
            "origem": origem_mat or {"codigo": cod_o, "turma": tur_o, "periodo": per},
            "destino": detalhes_destino or ({"codigo": cod_d, "turma": tur_d, "periodo": per} if tipo_n == "troca" else None),
            "calendario": info_cal,
        }
        con.execute(
            """INSERT INTO operacoes (
                id, chave_idempotencia, tipo, periodo, codigo_origem, turma_origem,
                codigo_destino, turma_destino, estado, dry_run, experimental,
                consentimento_confirmado, riscos_json, detalhes_json, mensagem, criado_em, atualizado_em
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                op_id, chave, tipo_n, per, cod_o, tur_o, cod_d, tur_d,
                "aguardando_confirmacao", int(bool(dry_run)), int(tipo_n == "trancamento"),
                0, json.dumps(riscos, ensure_ascii=False), json.dumps(detalhes, ensure_ascii=False),
                "Aguardando consentimento explícito do estudante.", agora, agora,
            ),
        )
        _registrar_evento_op(con, op_id, "aguardando_confirmacao", "Operação preparada e validada; aguardando confirmação explícita.")

    auditoria.registrar("operacao_academica_preparada", detalhe=f"{op_id} ({tipo_n} {cod_o}-{tur_o}, dry_run={bool(dry_run)})")
    return obter_operacao(op_id)  # type: ignore[return-value]


def _atualizar_estado(op_id: str, estado: str, mensagem: str, consentimento: Optional[bool] = None) -> Dict[str, Any]:
    agora = time.time()
    with _lock, _banco() as con:
        if consentimento is not None:
            con.execute(
                "UPDATE operacoes SET estado = ?, mensagem = ?, consentimento_confirmado = ?, atualizado_em = ? WHERE id = ?",
                (estado, mensagem, int(bool(consentimento)), agora, op_id),
            )
        else:
            con.execute(
                "UPDATE operacoes SET estado = ?, mensagem = ?, atualizado_em = ? WHERE id = ?",
                (estado, mensagem, agora, op_id),
            )
        _registrar_evento_op(con, op_id, estado, mensagem)
    obter_barramento().publicar("operacao_academica", {"id": op_id, "estado": estado, "mensagem": mensagem}, origem="academico")
    return obter_operacao(op_id)  # type: ignore[return-value]


async def executar_operacao(
    op_id: str,
    confirmado: bool,
    credenciais: Optional[CredenciaisSigaa] = None,
    urls: Optional[Dict[str, str]] = None,
    opcoes_cliente: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Executa uma operação preparada somente após consentimento explícito (`confirmado=True`).

    Se `dry_run=True` na operação, simula todas as validações e marca como `simulada`
    SEM enviar nenhum POST irreversível ao SIGAA.
    """
    op = obter_operacao(op_id)
    if not op:
        raise ValueError("Operação não encontrada.")
    if op["estado"] != "aguardando_confirmacao":
        raise ValueError(f"Operação {op_id} não pode ser executada no estado '{op['estado']}' (proteção contra reenvio).")
    if not confirmado:
        raise ValueError("Consentimento explícito obrigatório para prosseguir com a operação acadêmica.")

    # Trava independente de DRY RUN / simulação
    if op["dry_run"]:
        msg = (
            f"[SIMULAÇÃO / DRY RUN] Operação '{op['tipo']}' para {op['codigo_origem']}-{op['turma_origem']} "
            "validada com sucesso. Nenhuma alteração foi enviada ao SIGAA."
        )
        auditoria.registrar("operacao_academica_simulada", detalhe=f"{op_id} ({op['tipo']} {op['codigo_origem']}-{op['turma_origem']})")
        return _atualizar_estado(op_id, "simulada", msg, consentimento=True)

    if credenciais is None or not credenciais.preenchida():
        raise ValueError("Preencha as credenciais completas do SIGAA antes de executar uma operação real.")

    _atualizar_estado(op_id, "em_execucao", "Iniciando comunicação autenticada com o SIGAA...", consentimento=True)

    if op["tipo"] == "retirada":
        return await _executar_retirada_real(op, credenciais, urls=urls, opcoes_cliente=opcoes_cliente)
    if op["tipo"] == "trancamento":
        return await _executar_trancamento_experimental(op, credenciais, urls=urls, opcoes_cliente=opcoes_cliente)
    # Troca real: executa retirada segura e sinaliza etapa de matrícula no destino (com aviso explícito de risco)
    return await _executar_troca_real(op, credenciais, urls=urls, opcoes_cliente=opcoes_cliente)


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

            resp_tela = await sessao.acionar_menu_discente(ACAO_RETIRADA)
            fid, valor_cb, motivo = _selecionar_checkbox_unica(resp_tela.text, op["codigo_origem"], op["turma_origem"], nome_campo="matriculas")
            if motivo != "ok" or not fid or not valor_cb:
                return _atualizar_estado(
                    op["id"], "recusada",
                    f"Trava de segurança acionada antes da retirada ({motivo}). Nenhuma alteração foi enviada.",
                )

            montado = montar_submit_jsf(resp_tela.text, fid, sobrepor={"matriculas": valor_cb}, texto_botao="Retirar")
            if not montado:
                return _atualizar_estado(op["id"], "erro_seguro", "Botão de retirada não localizado no formulário. Nada irreversível ocorreu.")

            action, payload = montado
            url_post = action if action.startswith("http") else (sessao.urls["sigaa_base"] + action)

            # LIMIAR DE IRREVERSIBILIDADE: a partir deste POST o estado pode ter mudado no SIGAA.
            submetido = True
            resp_step = await sessao.post(url_post, data=payload, referer=str(resp_tela.url))

            # Se a tela de confirmação pedir senha, preenche e confirma
            soup_c = BeautifulSoup(resp_step.text, "html.parser")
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
                    resp_step = await sessao.post(url2, data=pay2, referer=str(resp_step.url))

            corpo = resp_step.text.lower()
            if "apenas uma retirada" in corpo or "permitido apenas uma" in corpo:
                return _atualizar_estado(
                    op["id"], "recusada",
                    "Recusada pelo SIGAA: apenas uma retirada por matrícula+turma é permitida pelo Portal do Discente.",
                )

            # Verificação posterior na tela de retirada
            resp_pos = await sessao.acionar_menu_discente(ACAO_RETIRADA)
            _, _, motivo_pos = _selecionar_checkbox_unica(resp_pos.text, op["codigo_origem"], op["turma_origem"], nome_campo="matriculas")
            if motivo_pos == "disciplina_nao_encontrada_na_tela":
                auditoria.registrar("retirada_confirmada", detalhe=f"{op['codigo_origem']}-{op['turma_origem']}")
                return _atualizar_estado(
                    op["id"], "concluida",
                    f"Retirada de {op['codigo_origem']}-{op['turma_origem']} confirmada e verificada no SIGAA.",
                )
            return _atualizar_estado(
                op["id"], "incerta",
                f"{op['codigo_origem']}-{op['turma_origem']} ainda apareceu ou não pôde ser confirmada após o envio. Confira no SIGAA e sincronize Minha Matrícula.",
            )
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
    """Fail-closed rigoroso: só avança se reconhecer explicitamente tela de trancamento
    com checkbox única da disciplina e botão final de confirmação."""
    submetido = False
    try:
        async with SessaoAutenticadaSigaa(credenciais, urls=urls, opcoes_cliente=opcoes_cliente) as sessao:
            ok, msg = await sessao.login()
            if not ok:
                return _atualizar_estado(op["id"], "erro_seguro", f"Login não concluído ({msg}).")

            resp_tela = None
            for acao in ACOES_TRANCAMENTO_CANDIDATAS:
                cand = await sessao.acionar_menu_discente(acao)
                if "trancament" in cand.text.lower():
                    fid, valor_cb, motivo = _selecionar_checkbox_unica(cand.text, op["codigo_origem"], op["turma_origem"], nome_campo="")
                    if motivo == "ok" and fid and valor_cb:
                        resp_tela = (cand, fid, valor_cb)
                        break

            if resp_tela is None:
                return _atualizar_estado(
                    op["id"], "recusada",
                    "Tela de trancamento indisponível (período fechado ou fluxo ainda não validado no SIGAA). Nenhuma ação irreversível foi executada.",
                )

            cand, fid, valor_cb = resp_tela
            montado = montar_submit_jsf(cand.text, fid, sobrepor=None, texto_botao="Confirmar")
            if not montado:
                return _atualizar_estado(
                    op["id"], "erro_seguro",
                    "Fail-closed: botão de confirmação do trancamento não identificado com segurança. Abortado sem efeitos.",
                )

            action, payload = montado
            url_post = action if action.startswith("http") else (sessao.urls["sigaa_base"] + action)
            submetido = True
            resp_pos = await sessao.post(url_post, data=payload, referer=str(cand.url))
            if "trancamento" in resp_pos.text.lower() and ("sucesso" in resp_pos.text.lower() or "solicitado" in resp_pos.text.lower()):
                return _atualizar_estado(op["id"], "concluida", "Solicitação de trancamento registrada (confira também no SIGAA).")
            return _atualizar_estado(
                op["id"], "incerta",
                "Resposta do trancamento experimental não pôde ser confirmada com certeza. Confira diretamente no SIGAA.",
            )
    except Exception as e:
        return _atualizar_estado(
            op["id"],
            "incerta" if submetido else "erro_seguro",
            f"Interrupção no trancamento ({type(e).__name__}) — {'estado INCERTO, confira no SIGAA' if submetido else 'abortado sem risco'}.",
        )


async def _executar_troca_real(
    op: Dict[str, Any],
    credenciais: CredenciaisSigaa,
    urls: Optional[Dict[str, str]] = None,
    opcoes_cliente: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Executa retirada da origem somente após confirmar sessão e registra a etapa de
    matrícula no destino com máxima transparência caso haja qualquer falha intermediária."""
    res_ret = await _executar_retirada_real(op, credenciais, urls=urls, opcoes_cliente=opcoes_cliente)
    if res_ret["estado"] != "concluida":
        return res_ret
    msg = (
        f"Etapa 1 concluída: {op['codigo_origem']}-{op['turma_origem']} retirada com sucesso. "
        f"Adicione/inicie o monitoramento imediato para {op['codigo_destino']}-{op['turma_destino']} "
        "ou confirme a matrícula no SIGAA e sincronize Minha Matrícula."
    )
    return _atualizar_estado(op["id"], "concluida", msg)


def reconciliar_operacao(op_id: str, snapshot_matricula: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Reconcilia uma operação `incerta` comparando com o snapshot mais recente de `Minha Matrícula`."""
    op = obter_operacao(op_id)
    if not op:
        raise ValueError("Operação não encontrada.")
    snap = snapshot_matricula if snapshot_matricula is not None else carregar_snapshot()
    if not snap.get("sincronizada"):
        raise ValueError("Sincronize Minha Matrícula com o SIGAA antes de reconciliar uma operação incerta.")

    cods_atuais = {(normalizar_codigo(m["codigo"]), str(m["turma"]).zfill(2)) for m in snap.get("disciplinas") or []}
    par_origem = (op["codigo_origem"], str(op["turma_origem"]).zfill(2))
    par_destino = (op["codigo_destino"], str(op["turma_destino"]).zfill(2)) if op["codigo_destino"] else None

    if op["tipo"] in ("retirada", "trancamento"):
        if par_origem not in cods_atuais:
            return _atualizar_estado(op_id, "concluida", f"Reconciliada via Minha Matrícula: {op['codigo_origem']}-{op['turma_origem']} não consta mais matriculada.")
        return _atualizar_estado(op_id, "recusada", f"Reconciliada via Minha Matrícula: {op['codigo_origem']}-{op['turma_origem']} continua matriculada.")

    if par_destino and par_destino in cods_atuais:
        return _atualizar_estado(op_id, "concluida", f"Reconciliada: matrícula confirmada no destino {op['codigo_destino']}-{op['turma_destino']}.")
    if par_origem in cods_atuais:
        return _atualizar_estado(op_id, "recusada", f"Reconciliada: você permanece matriculado na origem {op['codigo_origem']}-{op['turma_origem']}.")
    return _atualizar_estado(
        op_id, "incerta",
        f"Atenção na reconciliação: nem a origem ({op['codigo_origem']}-{op['turma_origem']}) nem o destino "
        f"({op['codigo_destino']}-{op['turma_destino']}) aparecem em Minha Matrícula. Confira no SIGAA.",
    )
