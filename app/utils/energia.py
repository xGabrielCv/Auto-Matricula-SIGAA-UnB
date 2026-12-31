"""
Impede o Windows de suspender o computador enquanto uma execução está em andamento.

A tela pode apagar normalmente; só a suspensão é adiada. O pedido vale para a thread que o
fez e acaba com ela, então um encerramento abrupto nunca deixa o computador acordado para sempre.
"""
from __future__ import annotations

import sys

_ES_CONTINUO, _ES_SISTEMA = 0x80000000, 0x00000001


class ManterAcordado:
    def __init__(self, ativo: bool = True):
        self.ativo = bool(ativo) and sys.platform == "win32"

    def _pedir(self, estado: int) -> None:
        try:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(estado))
        except Exception:
            self.ativo = False

    def ligar(self) -> None:
        if self.ativo:
            self._pedir(_ES_CONTINUO | _ES_SISTEMA)

    def desligar(self) -> None:
        if self.ativo:
            self._pedir(_ES_CONTINUO)
