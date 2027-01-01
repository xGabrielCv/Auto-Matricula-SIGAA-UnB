"""
Utilitários de responsividade da GUI — corrige um problema real relatado
pelo usuário: a janela abria com tamanho fixo (980x680) que podia ser maior
que a tela disponível (notebooks com resolução menor, escala de DPI, etc.),
ou pequena demais para o conteúdo de uma tela específica, sem nenhuma forma
de rolar para ver o que ficava cortado.

Duas correções, usadas em toda a GUI:

  1. `geometria_responsiva()` — calcula um tamanho de janela baseado na
     resolução REAL da tela (nunca maior que ela), centralizado, em vez de
     um valor fixo que pode não caber.
  2. `tornar_rolavel()` — envolve o conteúdo de uma tela num Canvas com
     scrollbar vertical (e mouse wheel), garantindo que MESMO se a janela
     for menor que o conteúdo, dá pra rolar até o fim — em vez de esconder
     controles sem nenhuma pista visual de que existem.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Tuple


def na_tela(widget: tk.Misc, funcao: Callable[[], None]) -> None:
    """Agenda `funcao` na janela a partir de outra thread; se ela já fechou, não há o que atualizar."""
    try:
        widget.after(0, funcao)
    except (RuntimeError, tk.TclError):
        pass


def geometria_responsiva(
    janela: tk.Misc,
    largura_ideal: int,
    altura_ideal: int,
    largura_min: int = 0,
    altura_min: int = 0,
    fracao_max_tela: float = 0.9,
) -> Tuple[int, int, int, int]:
    """
    Devolve (largura, altura, x, y) — um tamanho de janela que:
      - nunca ultrapassa `fracao_max_tela` da tela real (padrão 90%);
      - tenta usar o tamanho ideal quando a tela é grande o bastante;
      - nunca fica menor que o mínimo pedido, a menos que a própria tela
        seja menor que esse mínimo (nesse caso, usa a tela toda) — assim a
        janela NUNCA nasce maior do que cabe na tela do usuário.
      - já vem centralizada (x, y).
    """
    largura_tela = janela.winfo_screenwidth()
    altura_tela = janela.winfo_screenheight()

    limite_largura = int(largura_tela * fracao_max_tela)
    limite_altura = int(altura_tela * fracao_max_tela)

    largura = min(largura_ideal, limite_largura)
    altura = min(altura_ideal, limite_altura)

    if largura_min:
        largura = max(largura, min(largura_min, limite_largura))
    if altura_min:
        altura = max(altura, min(altura_min, limite_altura))

    x = max(0, (largura_tela - largura) // 2)
    y = max(0, (altura_tela - altura) // 2)
    return largura, altura, x, y


def aplicar_geometria_responsiva(
    janela: tk.Misc,
    largura_ideal: int,
    altura_ideal: int,
    largura_min: int = 0,
    altura_min: int = 0,
    fracao_max_tela: float = 0.9,
) -> None:
    largura, altura, x, y = geometria_responsiva(janela, largura_ideal, altura_ideal, largura_min, altura_min, fracao_max_tela)
    janela.geometry(f"{largura}x{altura}+{x}+{y}")
    # O tamanho MÍNIMO que o usuário pode encolher a janela nunca deve passar
    # do que ela já nasceu (senão o usuário fica "preso" sem poder diminuir
    # nem ver tudo) — usa o menor entre o mínimo desejado e o tamanho atual.
    if hasattr(janela, "minsize"):
        janela.minsize(min(largura_min or largura, largura), min(altura_min or altura, altura))


def tornar_rolavel(container: tk.Widget) -> ttk.Frame:
    """
    Envolve `container` (deve estar vazio) com um Canvas + Scrollbar vertical
    e devolve o Frame interno onde o conteúdo real deve ser colocado (em vez
    de `container` diretamente). Rolagem também funciona com a roda do mouse.

    Uso:
        corpo = tornar_rolavel(self)   # self é a Tela (ttk.Frame) da tela
        ttk.Label(corpo, text="...").pack(...)   # empacota em `corpo`, não em `self`
    """
    canvas = tk.Canvas(container, highlightthickness=0, borderwidth=0)
    scrollbar = ttk.Scrollbar(container, orient="vertical", command=canvas.yview)
    frame_interno = ttk.Frame(canvas)

    frame_interno.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
    janela_id = canvas.create_window((0, 0), window=frame_interno, anchor="nw")
    # O frame interno acompanha a largura do canvas (evita conteúdo cortado
    # horizontalmente ou uma faixa em branco à direita quando a janela é larga).
    canvas.bind("<Configure>", lambda e: canvas.itemconfigure(janela_id, width=e.width))
    # Conteúdo em grade não encolhe com o quadro; os textos dela se ajustam à área visível.
    canvas.bind("<Configure>", lambda _e: _ajustar_depois(
        [w for w in _descendentes(frame_interno) if w.winfo_class() == "TLabel"]), add="+")

    canvas.configure(yscrollcommand=scrollbar.set)
    canvas.pack(side="left", fill="both", expand=True)
    scrollbar.pack(side="right", fill="y")

    def _rolar_com_mouse(event):
        # Windows manda event.delta em múltiplos de 120; normaliza pra +-1 "clique" de roda.
        canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _ligar_mousewheel(_e):
        canvas.bind_all("<MouseWheel>", _rolar_com_mouse)

    def _desligar_mousewheel(_e):
        canvas.unbind_all("<MouseWheel>")

    # Só ativa a roda do mouse quando o cursor está sobre ESTA tela — evita
    # capturar a rolagem de outras telas quando o usuário troca de aba.
    canvas.bind("<Enter>", _ligar_mousewheel)
    canvas.bind("<Leave>", _desligar_mousewheel)

    return frame_interno


# ── Barras de botões que quebram de linha ────────────────────────────────
# Numa janela estreita (ou com a fonte ampliada) o pack corta ou some com os últimos botões da
# linha. Quando uma linha não cabe, os mesmos widgets passam para as linhas de baixo; quando volta
# a caber, retoma o arranjo original da tela.

_EM_BARRA = {"TButton", "TLabel", "TEntry", "TCombobox", "TSpinbox", "TCheckbutton", "TRadiobutton", "TFrame"}


def _par(valor) -> tuple:
    partes = [int(float(str(p))) for p in (valor if isinstance(valor, tuple) else str(valor).split())] or [0]
    return partes[0], partes[-1]


def _itens_da_barra(barra) -> list:
    guardados = getattr(barra, "_barra_original", None) or []
    empacotados = [(w, w.pack_info()) for w in barra.pack_slaves()]
    itens = [(w, info) for w, info in guardados if w.winfo_exists() and w.winfo_manager() == "place"] + empacotados
    if len(itens) < 2 or any(w.winfo_class() not in _EM_BARRA or info["side"] not in ("left", "right")
                             or info["fill"] in ("y", "both") for w, info in itens):
        return []
    return itens


def _quebrar_barra(evento) -> None:
    barra = evento.widget
    if getattr(barra, "_arrumando", False) or barra.winfo_width() < 60:
        return
    itens = _itens_da_barra(barra)
    if not itens:
        return
    for w, _info in itens:
        if hasattr(w, "_quebra_original"):
            w.configure(wraplength=w._quebra_original)
    borda = [int(float(str(p))) for p in barra.tk.splitlist(str(barra.cget("padding")) or "0")]
    esq, topo = borda[0], borda[1 % len(borda)]
    livre = barra.winfo_width() - esq - borda[2 if len(borda) > 2 else 0]
    espaco = {w: sum(_par(info["padx"])) + 2 * int(str(info["ipadx"])) for w, info in itens}
    total = sum(w.winfo_reqwidth() + espaco[w] for w, _info in itens)
    barra._arrumando = True
    try:
        if total <= livre:
            if getattr(barra, "_barra_original", None):
                for w, _info in itens:
                    w.place_forget()
                barra.configure(width=0, height=0)
                for w, info in itens:
                    w.pack(**info)
                barra._barra_original = None
            return
        if not getattr(barra, "_barra_original", None):
            for w, _info in itens:
                w.bind("<Configure>", lambda _e: barra.event_generate("<<Rearrumar>>"), add="+")
            barra.bind("<<Rearrumar>>", lambda e: e.widget.after_idle(_quebrar_barra, e), add="+")
        barra._barra_original = itens
        ordem = [i for i in itens if i[1]["side"] == "left"] + [i for i in reversed(itens) if i[1]["side"] == "right"]
        linhas, usado = [[]], 0
        for i, (w, info) in enumerate(ordem):
            if w.winfo_class() == "TLabel" and w.winfo_reqwidth() > livre:
                w._quebra_original = getattr(w, "_quebra_original", w.cget("wraplength"))
                w.configure(wraplength=livre)
            largura = min(w.winfo_reqwidth(), livre)
            # "Período:" não fica numa linha com o campo dele na outra.
            rotulo = w.winfo_class() == "TLabel" and str(w.cget("text")).endswith(":") and i + 1 < len(ordem)
            junto = ordem[i + 1][0].winfo_reqwidth() + max(6, espaco[w]) if rotulo else 0
            if linhas[-1] and usado + largura + junto > livre:
                linhas.append([])
                usado = 0
            linhas[-1].append((w, info, largura))
            usado += largura + max(6, espaco[w])
        y = topo
        for linha in linhas:
            altura = max(w.winfo_reqheight() for w, _i, _l in linha)
            elasticos = [w for w, info, _l in linha if int(info["expand"])]
            sobra = max(0, livre - sum(l + max(6, espaco[w]) for w, _i, l in linha)) // max(1, len(elasticos))
            x = esq
            for w, info, largura in linha:
                largura += sobra if w in elasticos else 0
                w.pack_forget()
                w.place(x=x, y=y + (altura - w.winfo_reqheight()) // 2, width=largura, bordermode="outside")
                x += largura + max(6, espaco[w])
            y += altura + 6
        barra.configure(width=total + esq + borda[2 if len(borda) > 2 else 0], height=y - 6 + borda[-1 if len(borda) == 4 else 1 % len(borda)])
    finally:
        barra._arrumando = False


def _descendentes(widget):
    for filho in widget.winfo_children():
        yield filho
        yield from _descendentes(filho)


def _ajustar_texto(rotulo) -> None:
    """Texto maior que o espaço visível quebra de linha em vez de ser cortado. Aqui ele só estreita:
    alargar de volta mudaria os quadros em volta, que pediriam outro ajuste, sem fim."""
    if not rotulo.winfo_exists() or not rotulo.winfo_viewable() or rotulo.winfo_manager() == "place":
        return
    livre, pai = rotulo.winfo_width(), rotulo
    while pai is not rotulo.winfo_toplevel():
        pai = pai.master
        livre = min(livre, pai.winfo_rootx() + pai.winfo_width() - rotulo.winfo_rootx())
    if 60 < livre < rotulo.winfo_reqwidth() - 1:
        rotulo._quebra_original = getattr(rotulo, "_quebra_original", rotulo.cget("wraplength"))
        rotulo.configure(wraplength=livre - 4)


def _ajustar_depois(textos: list) -> None:
    """Espera o layout assentar: no meio dele os quadros têm larguras provisórias."""
    if textos:
        textos[0]._root().after(40, lambda: [_ajustar_texto(w) for w in textos])


def _ajustar_textos_do_quadro(evento) -> None:
    _ajustar_depois([w for w in evento.widget.winfo_children() if w.winfo_class() == "TLabel"])


def _textos_ao_tamanho_original(evento) -> None:
    """Quando a JANELA muda de largura, os textos voltam ao original e se ajustam de novo ao espaço.
    Não pode depender da largura de um quadro: ela muda quando o texto quebra, e isso não teria fim."""
    janela = evento.widget
    if getattr(janela, "_largura_vista", 0) == janela.winfo_width():
        return
    janela._largura_vista = janela.winfo_width()
    for w in _descendentes(janela):
        if hasattr(w, "_quebra_original") and w.winfo_manager() != "place":  # a barra quebrada cuida dos seus
            w.configure(wraplength=w._quebra_original)


def barras_quebram_linha(raiz: tk.Misc) -> None:
    """Vale para toda barra e todo texto da interface, inclusive em janelas extras e listas montadas depois."""
    for classe in (raiz.winfo_class(), "Toplevel"):
        raiz.bind_class(classe, "<Configure>", _textos_ao_tamanho_original, add="+")
    for classe in ("TFrame", "TLabelframe"):
        for evento in ("<Configure>", "<Map>"):
            raiz.bind_class(classe, evento, _ajustar_textos_do_quadro, add="+")
    raiz.bind_class("TLabel", "<Configure>", lambda e: _ajustar_depois([e.widget]), add="+")
    raiz.bind_class("TFrame", "<Configure>", _quebrar_barra, add="+")
