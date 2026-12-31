"""
Gerenciador de notificações — ponto único que o motor (app/core/engine.py) chama.

Regras de ouro (seção 39 do pedido):
  1. Notificação é sempre secundária. Uma falha de Telegram/ntfy/alarme jamais
     pode parar ou atrasar o monitoramento.
  2. Todo envio é disparado como uma task assíncrona "fire-and-forget" —
     o motor nunca espera (`await`) uma notificação terminar.
  3. Um limitador de taxa (recuperado dos legados: deque de timestamps, N
     alertas por janela de tempo) evita spam caso uma vaga fique piscando
     disponível/indisponível repetidamente. Desde a seção 42 do pedido de
     continuação, o limite é POR (tipo de evento, disciplina) em vez de
     global — assim uma disciplina "piscando" vaga não consome a cota de
     outra disciplina que teve uma vaga nova de verdade. Eventos sem
     disciplina associada (ex: erro_critico) usam uma chave própria.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from datetime import datetime
from typing import Any, Dict, Optional

from app.core.credentials import CredenciaisNotificacao
from app.notifications.alarm import tocar_alarme
from app.notifications.ntfy import enviar_ntfy
from app.notifications.telegram import enviar_telegram
from app.notifications.webhook import enviar_webhook
from app.notifications.windows import enviar_windows
from app.notifications.email import configurado as email_configurado, enviar_email

# Passam pelo horário silencioso: mudam a matrícula da pessoa ou param o programa.
EVENTOS_URGENTES = {"matricula_sucesso", "matricula_incerta", "matricula_bloqueada", "parada_seguranca"}
EVENTOS_COM_LINK = {"vaga_detectada", "matricula_incerta", "parada_seguranca"}


def _duracao(segundos: Any) -> str:
    s = int(float(segundos or 0))
    if s < 60:
        return f"{s} s"
    return f"{s // 60} min" if s < 3600 else f"{s // 3600} h {s % 3600 // 60:02d} min"


MENSAGENS = {
    "vaga_detectada": lambda d: f"🚨 Vaga detectada em {d.get('codigo')}-{d.get('turma')} ({d.get('vagas')} vaga(s))!",
    "vaga_fechada": lambda d: f"📉 A vaga de {d.get('codigo')}-{d.get('turma')} foi ocupada ({_duracao(d.get('duracao_seg'))} aberta).",
    "matricula_incerta": lambda d: (f"⚠️ {d.get('codigo')}-{d.get('turma')}: a confirmação foi enviada, mas o SIGAA não respondeu. "
                                    "Confira suas turmas no portal; a busca continua."),
    "parada_seguranca": lambda d: f"🛑 Execução parada por segurança: {d.get('explicacao')}",
    "matricula_sucesso": lambda d: (
        f"🎉 Matrícula confirmada em {d.get('codigo')}-{d.get('turma')}!"
        if not d.get("dry_run") else f"🧪 [TESTE] Matrícula simulada com sucesso em {d.get('codigo')}-{d.get('turma')}."
    ),
    "matricula_falha": lambda d: f"❌ Tentativa de matrícula em {d.get('codigo')}-{d.get('turma')} falhou (o robô vai tentar de novo).",
    "matricula_bloqueada": lambda d: (f"🛑 {d.get('codigo')}-{d.get('turma')} bloqueada pelo SIGAA. "
                                      f"{d.get('explicacao') or 'Pré-requisito ou choque de horário.'} Essa disciplina saiu da busca."),
    "erro_critico": lambda d: f"💥 Erro crítico no worker {d.get('worker')}: {d.get('erro')}",
    # Fase 5
    "alerta_limiar": lambda d: (f"🔔 {d.get('titulo')}: {d.get('texto')}" if d.get("estado") == "ativo"
                                else f"✅ {d.get('texto')}"),
    "worker_reiniciado": lambda d: f"🧟 O worker W{d.get('worker')} travou ({d.get('parado_seg')}s sem progresso) e foi recriado.",
    "resumo_periodico": lambda d: d.get("texto", "📋 Resumo periódico"),
    "execucao_encerrada": lambda d: d.get("texto", "📋 Execução encerrada"),
}


class GerenciadorNotificacoes:
    def __init__(
        self,
        eventos_ativos: Dict[str, bool],
        canais_ativos: Dict[str, bool],
        credenciais: CredenciaisNotificacao,
        limite_janela: int = 5,
        janela_seg: int = 300,
        alarme_repeticoes: int = 3,
        alarme_duracao_seg: int = 20,
        logger: Optional[logging.Logger] = None,
        webhook_formato: str = "discord",
        email_cfg: Optional[Dict[str, Any]] = None,
        vaga_repetir_min: float = 0,
        silencio: Optional[Dict[str, Any]] = None,
        link: str = "",
    ):
        self.eventos_ativos = eventos_ativos
        self.canais_ativos = canais_ativos
        self.credenciais = credenciais
        self.limite_janela = limite_janela
        self.janela_seg = janela_seg
        self.alarme_repeticoes = alarme_repeticoes
        self.alarme_duracao_seg = alarme_duracao_seg
        self.log = logger or logging.getLogger("sniper")
        self.webhook_formato = webhook_formato
        self.email_cfg = email_cfg or {}
        self.vaga_repetir_seg = max(0.0, float(vaga_repetir_min or 0) * 60)
        silencio = silencio or {}
        self._silencio = {"ativa": bool(silencio.get("ativo")), "inicio": silencio.get("inicio", ""),
                          "fim": silencio.get("fim", ""), "dias": list(range(7))}
        self.link = link
        self._ultimo_aviso_vaga: Dict[str, float] = {}
        self._timestamps_por_chave: Dict[str, deque] = {}
        self._tarefas_em_voo: set = set()

    # erro_critico é raro e importante o suficiente pra nunca ser suprimido por
    # taxa — "eventos prioritários" (seção 42).
    EVENTOS_PRIORITARIOS = {"erro_critico"}

    def _chave_para(self, tipo: str, dados: Dict[str, Any]) -> str:
        codigo, turma = dados.get("codigo"), dados.get("turma")
        if codigo and turma:
            return f"{tipo}:{codigo}-{turma}"
        if dados.get("regra"):  # cada regra de alerta tem sua própria cota
            return f"{tipo}:{dados['regra']}"
        return f"{tipo}:geral"

    def _pode_notificar(self, chave: str) -> bool:
        agora = time.time()
        fila = self._timestamps_por_chave.setdefault(chave, deque())
        while fila and fila[0] < agora - self.janela_seg:
            fila.popleft()
        if len(fila) < self.limite_janela:
            fila.append(agora)
            return True
        return False

    def em_silencio(self, agora: Optional[datetime] = None) -> bool:
        from app.core.regras import dentro_da_janela
        return self._silencio["ativa"] and dentro_da_janela(self._silencio, agora)

    def _vaga_repetida(self, chave: str, dados: Dict[str, Any]) -> bool:
        """A mesma vaga é vista a cada busca: avisa quando abre ou aumenta e, se a pessoa
        quiser, de novo a cada N minutos enquanto continuar aberta."""
        if "nova" not in dados:
            return False
        agora = time.time()
        ultimo = self._ultimo_aviso_vaga.get(chave)
        if not dados["nova"] and ultimo is not None and not (self.vaga_repetir_seg and agora - ultimo >= self.vaga_repetir_seg):
            return True
        self._ultimo_aviso_vaga[chave] = agora
        return False

    def notificar_evento(self, tipo: str, dados: Dict[str, Any]) -> None:
        """Chamado de dentro do motor (síncrono, sem I/O). Agenda o envio real
        como uma task separada e retorna na hora."""
        if not self.eventos_ativos.get(tipo, False):
            return
        if tipo not in EVENTOS_URGENTES and self.em_silencio():
            return
        if tipo == "vaga_detectada" and self._vaga_repetida(self._chave_para(tipo, dados), dados):
            return
        if len(self._tarefas_em_voo) >= 64:
            self.log.warning('Fila de notificações cheia (64); evento não agendado. Monitoramento continua.')
            return

        chave = self._chave_para(tipo, dados)
        if tipo not in self.EVENTOS_PRIORITARIOS and not self._pode_notificar(chave):
            self.log.info(f"🔕 Notificação de '{chave}' suprimida (limite de {self.limite_janela}/{self.janela_seg}s por disciplina/evento atingido).")
            return

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self.log.warning("Gerenciador de notificações chamado fora de um loop assíncrono — ignorado.")
            return

        tarefa = loop.create_task(self._despachar(tipo, dados))
        self._tarefas_em_voo.add(tarefa)
        tarefa.add_done_callback(self._tarefas_em_voo.discard)

    async def _despachar(self, tipo: str, dados: Dict[str, Any]) -> None:
        gerador_msg = MENSAGENS.get(tipo)
        mensagem = gerador_msg(dados) if gerador_msg else f"Evento: {tipo} — {dados}"
        if dados.get("demo"):
            mensagem = "[DEMONSTRAÇÃO] " + mensagem  # modo demonstração: nunca parecer uma vaga real
        titulo = "SIGAA Sniper"
        link = self.link if tipo in EVENTOS_COM_LINK and not dados.get("demo") else ""
        texto = f"{mensagem}\n{link}" if link else mensagem

        if self.canais_ativos.get("telegram") and self.credenciais.telegram_configurado():
            await self._seguro("Telegram", enviar_telegram(self.credenciais.telegram_token, self.credenciais.telegram_chat_id, texto))

        if self.canais_ativos.get("ntfy") and self.credenciais.ntfy_configurado():
            await self._seguro("ntfy", enviar_ntfy(
                self.credenciais.ntfy_topic, titulo, mensagem, self.credenciais.ntfy_servidor, link=link,
                urgente=tipo in EVENTOS_URGENTES or tipo == "vaga_detectada"))

        if self.canais_ativos.get("windows"):
            await self._seguro("Windows", enviar_windows(titulo, mensagem))

        if self.canais_ativos.get("webhook") and self.credenciais.webhook_configurado():
            await self._seguro("Webhook", enviar_webhook(self.credenciais.webhook_url, self.webhook_formato, titulo, texto))

        if self.canais_ativos.get("email") and email_configurado(self.email_cfg, self.credenciais.email_senha):
            await self._seguro("E-mail", enviar_email(self.email_cfg, self.credenciais.email_senha,
                                                      f"SIGAA Sniper: {mensagem[:70]}", texto))

        if self.canais_ativos.get("alarme") and tipo in ("vaga_detectada", "matricula_sucesso"):
            await self._seguro("Alarme", tocar_alarme(self.alarme_repeticoes, self.alarme_duracao_seg))

    async def aguardar_pendentes(self, timeout: float = 8.0) -> None:
        """Dá um tempo para os envios em andamento terminarem (usado no fim da
        execução, antes de o loop do motor fechar)."""
        pendentes = [t for t in self._tarefas_em_voo if not t.done()]
        if pendentes:
            await asyncio.wait(pendentes, timeout=timeout)

    async def _seguro(self, nome_canal: str, corrotina) -> None:
        """Envolve qualquer canal: loga a falha e segue em frente, nunca propaga."""
        try:
            await corrotina
        except Exception as e:
            self.log.warning(f"⚠️ Falha ao enviar notificação via {nome_canal} (monitoramento continua): {type(e).__name__}")
