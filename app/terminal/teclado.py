"""
Teclado do modo terminal: tecla a tecla, sem ENTER, e menus navegáveis por setas.

Os menus continuam numerados. Num terminal de verdade dá para usar ↑ ↓ e ENTER, digitar o
número ou apertar ESC para voltar; com a entrada redirecionada (testes, scripts), a escolha
volta a ser uma linha digitada, exatamente como antes.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import time
from typing import Dict, List, Optional, Tuple

RE_OPCAO = re.compile(r"^\[([^\]]{1,3})\]\s*(.*)$", re.S)
_WINDOWS = {"H": "cima", "P": "baixo", "G": "inicio", "O": "fim", "I": "inicio", "Q": "fim"}
_ANSI = {"A": "cima", "B": "baixo", "H": "inicio", "F": "fim"}


class LeitorTeclas:
    """Lê uma tecla por vez sem esperar ENTER. No Windows usa msvcrt; em outros
    sistemas, termios. Setas, ENTER e ESC voltam pelo nome."""

    def __init__(self):
        self.disponivel = bool(sys.stdin) and hasattr(sys.stdin, "isatty") and sys.stdin.isatty()
        self._termios_original = None

    def __enter__(self):
        if self.disponivel and os.name != "nt":
            try:
                import termios
                import tty
                self._termios_original = termios.tcgetattr(sys.stdin)
                tty.setcbreak(sys.stdin.fileno())
            except Exception:
                self.disponivel = False
        return self

    def __exit__(self, *_):
        if self._termios_original is not None:
            import termios
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self._termios_original)

    def ler(self) -> Optional[str]:
        if not self.disponivel:
            return None
        try:
            if os.name == "nt":
                import msvcrt
                if not msvcrt.kbhit():
                    return None
                tecla = msvcrt.getwch()
                if tecla in ("\x00", "\xe0"):
                    return _WINDOWS.get(msvcrt.getwch(), "")
            else:
                import select
                if not select.select([sys.stdin], [], [], 0)[0]:
                    return None
                tecla = os.read(sys.stdin.fileno(), 1).decode("utf-8", "ignore")
                if tecla == "\x1b" and select.select([sys.stdin], [], [], 0.02)[0]:
                    return _ANSI.get(os.read(sys.stdin.fileno(), 8).decode("utf-8", "ignore")[-1:], "")
            if tecla == "\x03":
                raise KeyboardInterrupt
            return {"\r": "enter", "\n": "enter", "\x1b": "esc", "\x08": "apagar", "\x7f": "apagar"}.get(tecla, tecla.lower())
        except KeyboardInterrupt:
            raise
        except Exception:
            return None

    def esperar(self, segundos: Optional[float] = None) -> Optional[str]:
        limite = None if segundos is None else time.monotonic() + segundos
        while limite is None or time.monotonic() < limite:
            tecla = self.ler()
            if tecla:
                return tecla
            time.sleep(0.02)
        return None


def _ansi_ligado() -> bool:
    if not (sys.stdout and hasattr(sys.stdout, "isatty") and sys.stdout.isatty()):
        return False
    if os.name != "nt":
        return os.environ.get("TERM", "") != "dumb"
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        saida, modo = k32.GetStdHandle(-11), wintypes.DWORD()
        return bool(k32.GetConsoleMode(saida, ctypes.byref(modo)) and k32.SetConsoleMode(saida, modo.value | 4))
    except Exception:
        return False


def interativo() -> bool:
    return bool(sys.stdin) and hasattr(sys.stdin, "isatty") and sys.stdin.isatty() and _ansi_ligado()


# ── Menu: as opções são anunciadas uma a uma e a escolha é lida no fim ────

_opcoes: List[Tuple[str, str]] = []
_titulo = [""]
_ultima_escolha: Dict[str, str] = {}


def novo_menu(titulo: str) -> None:
    _opcoes.clear()
    _titulo[0] = titulo


def opcao(texto: str) -> None:
    """Anuncia uma linha "[tecla] rótulo" do menu atual."""
    m = RE_OPCAO.match(texto)
    if m and interativo():
        _opcoes.append((m.group(1).strip(), m.group(2)))
    else:
        print(texto)


def _tecla_de_volta(opcoes: List[Tuple[str, str]]) -> Optional[str]:
    return next((t for t, r in reversed(opcoes) if r.lower().startswith(("voltar", "sair", "salvar e voltar", "cancelar"))), None)


def ler_escolha(convite: str = "Escolha", inicial: Optional[str] = None) -> str:
    opcoes = list(_opcoes)
    _opcoes.clear()
    if not opcoes or not interativo():
        return input(f"\n{convite}: ").strip()
    titulo = _titulo[0]
    teclas = [t.lower() for t, _r in opcoes]
    preferida = (_ultima_escolha.get(titulo) or inicial or teclas[0]).lower()
    atual = teclas.index(preferida) if preferida in teclas else 0
    digitado = ""
    largura = max(30, shutil.get_terminal_size((100, 30)).columns - 6)
    margem = max(len(t) for t in teclas) + 2
    dica = "↑ ↓ e ENTER escolhem · o número vai direto" + (" · ESC volta" if _tecla_de_volta(opcoes) else "")

    def desenhar(primeira: bool) -> None:
        if not primeira:
            sys.stdout.write(f"\x1b[{len(opcoes) + 2}F")
        for i, (tecla, rotulo) in enumerate(opcoes):
            linha = f" {('[' + tecla + ']').rjust(margem)} {rotulo}"[:largura]
            sys.stdout.write(f"\x1b[2K\x1b[7m›{linha} \x1b[0m\n" if i == atual else f"\x1b[2K {linha}\n")
        sys.stdout.write(f"\x1b[2K\n\x1b[2K\x1b[2m{(convite + ': ' + digitado) if digitado else dica}\x1b[0m\n")
        sys.stdout.flush()

    sys.stdout.write("\x1b[?25l")
    try:
        with LeitorTeclas() as leitor:
            desenhar(True)
            while True:
                tecla = leitor.esperar()
                if tecla in ("cima", "baixo"):
                    atual, digitado = (atual + (1 if tecla == "baixo" else -1)) % len(opcoes), ""
                elif tecla in ("inicio", "fim"):
                    atual, digitado = 0 if tecla == "inicio" else len(opcoes) - 1, ""
                elif tecla == "esc":
                    volta = _tecla_de_volta(opcoes)
                    if volta and not digitado:
                        if titulo:
                            return volta
                        atual = teclas.index(volta.lower())  # menu principal: ESC só aponta para Sair
                    digitado = ""
                elif tecla == "apagar":
                    digitado = digitado[:-1]
                elif tecla == "enter":
                    _ultima_escolha[titulo] = teclas[atual]
                    return opcoes[atual][0]
                elif tecla and len(tecla) == 1 and any(t.startswith(digitado + tecla) for t in teclas):
                    digitado += tecla
                    if digitado in teclas:
                        atual = teclas.index(digitado)
                        if not any(t != digitado and t.startswith(digitado) for t in teclas):
                            _ultima_escolha[titulo] = digitado
                            return opcoes[atual][0]
                desenhar(False)
    finally:
        sys.stdout.write("\x1b[?25h")
        sys.stdout.flush()


def contagem(texto: str, segundos: int) -> Optional[str]:
    """Conta regressiva numa linha só. Devolve a tecla apertada ou None se o tempo acabou."""
    with LeitorTeclas() as leitor:
        for resta in range(segundos, 0, -1):
            sys.stdout.write(f"\r  {texto.format(resta=resta)}   ")
            sys.stdout.flush()
            tecla = leitor.esperar(1.0)
            if tecla:
                print()
                return tecla
    print()
    return None
