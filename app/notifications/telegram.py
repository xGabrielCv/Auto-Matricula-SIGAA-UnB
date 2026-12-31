"""
Notificação via Telegram — recuperado de legacy/monitores_selenium/Monitorador_Com_Telegram.py.

A chamada HTTP é exatamente a mesma (POST JSON em .../bot{token}/sendMessage),
só trocamos `requests` (síncrono) por `httpx.AsyncClient` (assíncrono) para
não bloquear o loop de eventos do motor de matrícula.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

import httpx

TELEGRAM_API = "https://api.telegram.org/bot{token}/sendMessage"
TELEGRAM_ATUALIZACOES = "https://api.telegram.org/bot{token}/getUpdates"


async def enviar_telegram(token: str, chat_id: str, mensagem: str, timeout: float = 15.0) -> None:
    """Levanta exceção em caso de falha — quem chama decide como tratar (ver manager.py,
    que sempre engole a exceção para não derrubar o monitor)."""
    if not token or not chat_id:
        raise ValueError("Token ou chat_id do Telegram não configurados.")
    url = TELEGRAM_API.format(token=token)
    # Sem parse_mode de propósito (bug real corrigido): com "Markdown", qualquer
    # "_", "*" ou "[" solto no texto (ex: o repr de um erro em "erro_critico")
    # fazia o Telegram recusar a mensagem inteira com HTTP 400 "can't parse
    # entities". Nenhuma mensagem do programa usa formatação Markdown.
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, json={"chat_id": chat_id, "text": mensagem})
        resp.raise_for_status()


async def testar_telegram(token: str, chat_id: str) -> str:
    """Usado pelo botão 'Enviar notificação de teste' da GUI/terminal."""
    await enviar_telegram(token, chat_id, "✅ SIGAA Sniper: notificação de teste do Telegram funcionando!")
    return "Mensagem de teste enviada com sucesso."


AJUDA_COMANDOS = ("Comandos do SIGAA Sniper:\n/status  como está a execução\n/vagas  última leitura de cada disciplina\n"
                  "/pausar  para de buscar, mantendo as sessões\n/retomar  volta a buscar\n/parar  encerra a execução")


class ComandosTelegram:
    """Comandos recebidos pelo bot enquanto uma execução está em andamento.

    Só o chat configurado é obedecido; mensagens de outros chats são descartadas sem resposta.
    Os comandos leem, pausam, retomam ou param: nada aqui inicia matrícula nem muda o DRY RUN."""

    ESPERA_LONGA_SEG = 25

    def __init__(self, motor: Any, token: str, chat_id: str, logger: Optional[logging.Logger] = None):
        self.motor, self.token, self.chat_id = motor, token, str(chat_id).strip()
        self.log = logger or logging.getLogger("sniper")

    def responder(self, texto: str) -> str:
        comando = (texto or "").strip().split("@")[0].split(" ")[0].lower()
        m = self.motor
        if comando == "/status":
            from app.core.alertas import texto_resumo_periodico
            return texto_resumo_periodico(m.snapshot()) + ("\n⏸️ Pausada." if m.pausado else "")
        if comando == "/vagas":
            linhas = [f"{a['chave']}: {a['estado_rotulo']}" + (f" ({a['vagas']} vaga(s))" if a["vagas"] else "")
                      for a in m.snapshot()["alvos"]]
            return "\n".join(linhas) or "Nenhuma disciplina na execução."
        if comando == "/pausar":
            return "⏸️ Buscas pausadas. Use /retomar para voltar." if m.pausar() else "A execução já estava pausada."
        if comando == "/retomar":
            return "▶️ Buscas retomadas." if m.retomar() else "Não há pausa sua para retomar."
        if comando == "/parar":
            m.parar()
            return "🛑 Encerrando a execução."
        return AJUDA_COMANDOS

    async def rodar(self) -> None:
        deslocamento: Optional[int] = None
        async with httpx.AsyncClient(timeout=self.ESPERA_LONGA_SEG + 10) as cliente:
            while not self.motor.stop_event.is_set():
                try:
                    # Na primeira volta (-1) descarta o que chegou antes desta execução.
                    resp = await cliente.get(TELEGRAM_ATUALIZACOES.format(token=self.token), params={
                        "offset": -1 if deslocamento is None else deslocamento,
                        "timeout": 0 if deslocamento is None else self.ESPERA_LONGA_SEG, "allowed_updates": '["message"]'})
                    if resp.status_code in (401, 404):
                        self.log.warning("Comandos do Telegram desligados: o token foi recusado.", extra={"worker_id": "MAIN"})
                        return
                    resp.raise_for_status()
                    recebidas = resp.json().get("result", [])
                    primeira, deslocamento = deslocamento is None, max([deslocamento or 0, *(u["update_id"] + 1 for u in recebidas)])
                    for u in [] if primeira else recebidas:
                        msg = u.get("message") or {}
                        if str((msg.get("chat") or {}).get("id")) == self.chat_id and str(msg.get("text", "")).startswith("/"):
                            await enviar_telegram(self.token, self.chat_id, self.responder(msg["text"]))
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # serviço de apoio: nunca atrapalha a execução nem registra o token
                    self.log.info(f"Comandos do Telegram sem resposta ({type(e).__name__}); tentando de novo.",
                                  extra={"worker_id": "MAIN"})
                    await asyncio.sleep(10)
