"""
Proteção de carga do motor (Fase 4 — sugestões 071, 073 e 039).

  - LimitadorTaxa  → teto de buscas por segundo para o PROGRAMA INTEIRO (token
    bucket), qualquer que seja o número de workers. As etapas de matrícula
    (seleção/confirmação) NÃO passam por ele: uma vaga encontrada nunca espera.
  - Semáforo de logins (073) → no máximo N logins ao mesmo tempo no CAS (em
    vez de 20 workers entrando todos no mesmo instante).
  - Disjuntor (039) → quando o SIGAA dá sinais de sobrecarga ou queda (tempo
    esgotado, falha de rede, HTTP 429/502/503/504 seguidos), TODOS os workers
    param de buscar; depois de uma espera, só um worker faz uma busca de teste
    ("meio aberto"). Deu certo → volta ao normal. Falhou → espera o dobro.
    Antes, cada falha levava a um relogin imediato: com o SIGAA fora do ar,
    20 workers ficavam tentando login em laço.

As primitivas asyncio são criadas só dentro do loop do motor (nunca no
__init__), evitando o problema de "event loop diferente" em Python 3.9.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import threading
import time
from typing import Callable, Optional

# Respostas HTTP que indicam sobrecarga/indisponibilidade do servidor (não sessão expirada).
STATUS_SOBRECARGA = {429, 502, 503, 504}


def parse_retry_after(valor: Optional[str], max_seg: float = 120.0) -> Optional[float]:
    """Interpreta o cabeçalho HTTP `Retry-After` (segundos ou data HTTP), limitado ao teto seguro."""
    if not valor:
        return None
    texto = str(valor).strip()
    if not texto:
        return None
    try:
        seg = float(texto)
    except ValueError:
        try:
            dt = parsedate_to_datetime(texto)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            seg = (dt - datetime.now(timezone.utc)).total_seconds()
        except Exception:
            return None
    if seg <= 0:
        return None
    return min(float(max_seg), max(1.0, seg))


class LimitadorTaxa:
    """Token bucket: no máximo `por_segundo` aquisições por segundo, com
    pequena rajada de até 1 segundo de tokens. `por_segundo <= 0` desliga."""

    def __init__(self, por_segundo: float, compartilhar_global: bool = False):
        self.por_segundo = float(por_segundo or 0)
        self.compartilhar_global = bool(compartilhar_global)
        self._tokens = max(1.0, self.por_segundo)
        self._ultimo = time.monotonic()
        self._lock: Optional[asyncio.Lock] = None
        self.esperas = 0  # quantas vezes alguém precisou esperar (telemetria)

    @property
    def ativo(self) -> bool:
        return self.por_segundo > 0

    def _repor(self) -> None:
        agora = time.monotonic()
        self._tokens = min(max(1.0, self.por_segundo), self._tokens + (agora - self._ultimo) * self.por_segundo)
        self._ultimo = agora

    async def adquirir(self) -> None:
        if not self.ativo:
            return
        if self.compartilhar_global:
            antes = _limitador_global.esperas
            await _limitador_global.adquirir(taxa_local=self.por_segundo)
            if _limitador_global.esperas > antes:
                self.esperas += 1
            return
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            self._repor()
            if self._tokens < 1:
                self.esperas += 1
                await asyncio.sleep((1 - self._tokens) / self.por_segundo)
                self._repor()
            self._tokens -= 1


class LimitadorTaxaGlobal:
    """Token bucket thread-safe compartilhado entre todos os módulos (motor,
    catálogo, Minha Matrícula e operações acadêmicas), mesmo em threads ou
    event loops distintos. Garante que a soma de atividades simultâneas nunca
    ultrapasse o limite global de requisições por segundo ao SIGAA."""

    def __init__(self, por_segundo: float = 0.0):
        self._lock = threading.Lock()
        self.por_segundo = max(0.0, float(por_segundo or 0.0))
        self._tokens = max(1.0, self.por_segundo) if self.por_segundo > 0 else 1.0
        self._ultimo = time.monotonic()
        self.esperas = 0
        self.aquisicoes = 0

    @property
    def ativo(self) -> bool:
        return self.por_segundo > 0

    def configurar(self, por_segundo: float) -> None:
        with self._lock:
            self.por_segundo = max(0.0, float(por_segundo or 0.0))
            self._tokens = min(self._tokens, max(1.0, self.por_segundo)) if self.por_segundo > 0 else 1.0
            self._ultimo = time.monotonic()

    def _reservar_espera(self, taxa_local: Optional[float] = None) -> float:
        with self._lock:
            taxa_efetiva = self.por_segundo
            if taxa_local and taxa_local > 0:
                taxa_efetiva = min(taxa_efetiva, float(taxa_local)) if taxa_efetiva > 0 else float(taxa_local)
            if taxa_efetiva <= 0:
                self.aquisicoes += 1
                return 0.0
            agora = time.monotonic()
            cap = max(1.0, taxa_efetiva)
            self._tokens = min(cap, self._tokens + (agora - self._ultimo) * taxa_efetiva)
            self._ultimo = agora
            espera = 0.0
            if self._tokens < 1.0:
                espera = (1.0 - self._tokens) / taxa_efetiva
                self.esperas += 1
            self._tokens -= 1.0
            self.aquisicoes += 1
            return max(0.0, espera)

    async def adquirir(self, taxa_local: Optional[float] = None) -> None:
        espera = self._reservar_espera(taxa_local=taxa_local)
        if espera > 0:
            await asyncio.sleep(espera)

    def adquirir_sync(self, taxa_local: Optional[float] = None) -> None:
        espera = self._reservar_espera(taxa_local=taxa_local)
        if espera > 0:
            time.sleep(espera)

    def estatisticas(self) -> dict:
        with self._lock:
            return {
                "por_segundo": self.por_segundo,
                "ativo": self.por_segundo > 0,
                "aquisicoes": self.aquisicoes,
                "esperas": self.esperas,
            }


_limitador_global = LimitadorTaxaGlobal(0.0)


def obter_limitador_global() -> LimitadorTaxaGlobal:
    return _limitador_global


def configurar_limitador_global(por_segundo: float) -> LimitadorTaxaGlobal:
    _limitador_global.configurar(por_segundo)
    return _limitador_global


class RitmoAdaptativo:
    """Multiplica o intervalo entre buscas quando o SIGAA começa a sofrer e volta ao normal
    aos poucos. Reage antes do disjuntor, que só abre depois de falhas seguidas.

    A referência é a menor latência recente (média móvel que desce rápido e sobe devagar):
    o que conta é o SIGAA ficar lento em relação a ele mesmo, não um número fixo."""

    FATOR_MAX = 4.0
    PISO_LENTO_MS = 800.0

    def __init__(self, ativo: bool = True):
        self.ativo = bool(ativo)
        self.fator = 1.0
        self.referencia_ms: Optional[float] = None
        self._ultimo_aumento = 0.0

    def _aumentar(self, passo: float) -> None:
        agora = time.monotonic()
        if agora - self._ultimo_aumento < 1.0:  # vários workers veem a mesma lentidão: conta uma vez
            return
        self._ultimo_aumento = agora
        self.fator = min(self.FATOR_MAX, self.fator * passo)

    def registrar_latencia(self, ms: float) -> None:
        if not self.ativo:
            return
        ref = self.referencia_ms
        self.referencia_ms = ms if ref is None else ref + (ms - ref) * (0.3 if ms < ref else 0.01)
        if ms > self.PISO_LENTO_MS and ms > 2.5 * self.referencia_ms:
            self._aumentar(1.3)
        elif self.fator > 1.0:
            self.fator = max(1.0, self.fator - 0.03)

    def registrar_sobrecarga(self) -> None:
        if self.ativo:
            self._aumentar(1.6)

    def snapshot(self) -> dict:
        return {"ativo": self.ativo, "fator": round(self.fator, 2),
                "referencia_ms": None if self.referencia_ms is None else round(self.referencia_ms)}


class Disjuntor:
    """Fechado (normal) → aberto (ninguém busca) → meio aberto (uma busca de teste)."""

    def __init__(self, limiar_falhas: int = 8, espera_inicial_seg: float = 15.0, espera_max_seg: float = 120.0,
                 ativo: bool = True, ao_mudar: Optional[Callable[[str, float], None]] = None):
        self.ativo = ativo
        self.limiar = limiar_falhas
        self.espera_inicial = espera_inicial_seg
        self.espera_max = espera_max_seg
        self.estado = "fechado"
        self.falhas_seguidas = 0
        self.espera_atual = espera_inicial_seg
        self.reabre_em = 0.0
        self.sonda: Optional[int] = None
        self.sonda_desde = 0.0
        self.prazo_sonda_seg = 30.0  # sonda que não responde nesse prazo é substituída por outro worker
        self.aberturas = 0
        self._ao_mudar = ao_mudar or (lambda _estado, _espera: None)
        self._acordar: Optional[asyncio.Event] = None
        self._acordar_loop: Optional[asyncio.AbstractEventLoop] = None

    def _evento_acordar(self) -> asyncio.Event:
        loop = asyncio.get_running_loop()
        if self._acordar is None or self._acordar_loop is not loop:
            self._acordar = asyncio.Event()
            self._acordar_loop = loop
        return self._acordar

    def _notificar(self) -> None:
        ev = self._acordar
        if ev is not None:
            try:
                if self._acordar_loop is asyncio.get_running_loop():
                    ev.set()
            except RuntimeError:
                pass

    def registrar_sucesso(self) -> None:
        self.falhas_seguidas = 0
        if self.estado != "fechado":
            self.estado = "fechado"
            self.sonda = None
            self.espera_atual = self.espera_inicial
            self._notificar()
            self._ao_mudar("fechado", 0.0)

    def registrar_falha(self, retry_after: Optional[float] = None) -> None:
        if not self.ativo:
            return
        self.falhas_seguidas += 1
        espera_srv = min(self.espera_max, max(1.0, float(retry_after))) if retry_after and retry_after > 0 else None
        if self.estado == "meio_aberto":
            self.espera_atual = min(self.espera_max, self.espera_atual * 2)
            self._abrir(espera_srv)
        elif self.estado == "fechado" and self.falhas_seguidas >= self.limiar:
            self._abrir(espera_srv)
        elif self.estado == "aberto" and espera_srv is not None:
            self.reabre_em = max(self.reabre_em, time.monotonic() + espera_srv)

    def _abrir(self, espera_override: Optional[float] = None) -> None:
        self.estado = "aberto"
        self.sonda = None
        self.aberturas += 1
        espera = max(self.espera_atual, espera_override) if espera_override is not None else self.espera_atual
        self.reabre_em = time.monotonic() + espera
        self._ao_mudar("aberto", espera)

    def segundos_para_reabrir(self) -> float:
        return max(0.0, self.reabre_em - time.monotonic()) if self.estado == "aberto" else 0.0

    async def liberar(self, worker_id: int, parado: Callable[[], bool]) -> None:
        """Espera até este worker poder buscar. No estado aberto ninguém passa;
        quando a espera vence, o primeiro worker vira a "sonda" (meio aberto)."""
        while self.ativo and not parado():
            if self.estado == "fechado":
                return
            agora = time.monotonic()
            if self.estado == "aberto" and agora >= self.reabre_em:
                self.estado = "meio_aberto"
                self.sonda, self.sonda_desde = worker_id, agora
                self._ao_mudar("meio_aberto", 0.0)
                return
            if self.estado == "meio_aberto":
                if self.sonda == worker_id:
                    return
                if agora - self.sonda_desde > self.prazo_sonda_seg:  # sonda travada em outro ponto
                    self.sonda, self.sonda_desde = worker_id, agora
                    return
            ev = self._evento_acordar()
            ev.clear()
            if self.estado == "fechado":
                return
            pausa = min(0.25, max(0.01, self.segundos_para_reabrir())) if self.estado == "aberto" else 0.25
            try:
                await asyncio.wait_for(ev.wait(), timeout=pausa)
            except asyncio.TimeoutError:
                pass
