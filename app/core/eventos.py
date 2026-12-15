"""
Barramento de eventos interno e deduplicação (SIGAA Sniper 7.0.0).

Inspirado na separação orientada a eventos do projeto `matriculaAA` (Leonardo),
mas implementado 100% localmente em memória — sem Kafka, brokers externos ou
infraestrutura distribuída.

Garantias:
  - Thread-safe: pode ser publicado pela thread asyncio do motor e assinado
    pelas interfaces (Web, GUI, terminal), notificações ou telemetria.
  - Isolamento de falhas: uma exceção num assinante nunca derruba o publicador
    nem impede os outros assinantes de receberem o evento.
  - Deduplicação opcional por chave + janela de tempo (evita rajadas repetidas
    de um mesmo evento de vaga/alerta).
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple


Assinante = Callable[["Evento"], None]


@dataclass(frozen=True)
class Evento:
    tipo: str
    dados: Dict[str, Any] = field(default_factory=dict)
    origem: str = "core"
    timestamp: float = field(default_factory=time.time)
    chave_dedup: Optional[str] = None
    seq: int = 0


class BarramentoEventos:
    """Pub/sub local thread-safe com deduplicação e histórico circular."""

    def __init__(self, max_historico: int = 200):
        self._lock = threading.RLock()
        self._assinantes: Dict[str, List[Assinante]] = {}
        self._assinantes_globais: List[Assinante] = []
        self._historico: Deque[Evento] = deque(maxlen=max_historico)
        self._dedup: Dict[str, float] = {}
        self._seq = 0
        self._total_publicados = 0
        self._total_deduplicados = 0
        self._erros_assinantes = 0

    def assinar(self, tipo: Optional[str], callback: Assinante) -> Callable[[], None]:
        """Assina um tipo específico (`tipo="vaga_detectada"`) ou todos (`tipo=None`).
        Devolve função de cancelamento da assinatura."""
        with self._lock:
            if tipo is None or tipo == "*":
                if callback not in self._assinantes_globais:
                    self._assinantes_globais.append(callback)
            else:
                lista = self._assinantes.setdefault(tipo, [])
                if callback not in lista:
                    lista.append(callback)

        def cancelar() -> None:
            self.desassinar(tipo, callback)

        return cancelar

    def desassinar(self, tipo: Optional[str], callback: Assinante) -> None:
        with self._lock:
            if tipo is None or tipo == "*":
                if callback in self._assinantes_globais:
                    self._assinantes_globais.remove(callback)
            else:
                lista = self._assinantes.get(tipo)
                if lista and callback in lista:
                    lista.remove(callback)

    def publicar(
        self,
        tipo: str,
        dados: Optional[Dict[str, Any]] = None,
        origem: str = "core",
        chave_dedup: Optional[str] = None,
        janela_dedup_seg: float = 0.0,
    ) -> Optional[Evento]:
        """Publica um evento. Se `chave_dedup` já tiver sido publicada dentro de
        `janela_dedup_seg`, descarta silenciosamente e retorna None."""
        agora = time.time()
        with self._lock:
            if chave_dedup and janela_dedup_seg > 0:
                ultimo = self._dedup.get(chave_dedup)
                if ultimo is not None and (agora - ultimo) < janela_dedup_seg:
                    self._total_deduplicados += 1
                    return None
                self._dedup[chave_dedup] = agora
                if len(self._dedup) > 2048:
                    corte = agora - max(janela_dedup_seg, 300.0)
                    self._dedup = {k: v for k, v in self._dedup.items() if v >= corte}

            self._seq += 1
            self._total_publicados += 1
            evento = Evento(
                tipo=tipo,
                dados=dict(dados or {}),
                origem=origem,
                timestamp=agora,
                chave_dedup=chave_dedup,
                seq=self._seq,
            )
            self._historico.append(evento)
            alvos = list(self._assinantes.get(tipo, ())) + list(self._assinantes_globais)

        for cb in alvos:
            try:
                cb(evento)
            except Exception:
                with self._lock:
                    self._erros_assinantes += 1
        return evento

    def recentes(self, tipo: Optional[str] = None, limite: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            itens = list(self._historico)
        if tipo:
            itens = [e for e in itens if e.tipo == tipo]
        return [
            {"seq": e.seq, "tipo": e.tipo, "origem": e.origem, "timestamp": e.timestamp, "dados": dict(e.dados)}
            for e in itens[-limite:]
        ]

    def estatisticas(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "publicados": self._total_publicados,
                "deduplicados": self._total_deduplicados,
                "erros_assinantes": self._erros_assinantes,
                "assinantes_globais": len(self._assinantes_globais),
                "tipos_assinados": len(self._assinantes),
                "historico_atual": len(self._historico),
            }

    def limpar(self) -> None:
        with self._lock:
            self._historico.clear()
            self._dedup.clear()


_barramento_padrao: Optional[BarramentoEventos] = None
_lock_padrao = threading.Lock()


def obter_barramento() -> BarramentoEventos:
    global _barramento_padrao
    if _barramento_padrao is None:
        with _lock_padrao:
            if _barramento_padrao is None:
                _barramento_padrao = BarramentoEventos()
    return _barramento_padrao
