"""Gráficos da interface gráfica (ao vivo e do histórico), com os mesmos dados e as mesmas cores da Interface Web."""
from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.gui import tema
from app.gui.responsive import aplicar_geometria_responsiva, tornar_rolavel
from app.gui.tema import cor

# Mesmos tons de app/web/static/app.css (--serie-1 a --serie-7 e --calor-1 a --calor-5), sempre nesta ordem.
_SERIES = {"claro": ("#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#4a3aa7"),
           "escuro": ("#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#008300", "#9085e9")}
_CALOR = {"claro": ("#86b6ef", "#5598e7", "#2a78d6", "#1c5cab", "#104281"),
          "escuro": ("#184f95", "#256abf", "#3987e5", "#6da7ec", "#b7d3f6")}
_FONTE = ("Segoe UI", 8)


def _tela(pai, altura: int) -> tk.Canvas:
    fundo = tema.SUPERFICIE_ESCURA if tema._tema_atual == "escuro" else "#ffffff"
    return tk.Canvas(pai, height=altura, background=fundo, highlightthickness=0)


def _ao_passar(tela: tk.Canvas, item: int, mostrar: Callable[[str], None], texto: str) -> None:
    tela.tag_bind(item, "<Enter>", lambda _e: mostrar(texto))
    tela.tag_bind(item, "<Leave>", lambda _e: mostrar(""))


def cor_da_serie(i: int) -> str:
    return _SERIES[tema._tema_atual][i]


def _numero(valor: float) -> str:
    return f"{valor:.4g}".replace(".", ",") if valor < 1000 else f"{valor:.0f}"


def barras(pai, rotulos: List[str], valores: List[float], unidade: str, mostrar: Callable[[str], None]) -> tk.Canvas:
    """Uma barra por rótulo. O valor de cada uma aparece ao passar o mouse; o maior fica escrito."""
    tela = _tela(pai, 130)

    def desenhar(_evento=None):
        tela.delete("all")
        largura, altura, esq, base = max(tela.winfo_width(), 200), 130, 8, 108
        maior = max(valores, default=0)
        tela.create_line(esq, base, largura - esq, base, fill=cor("#57606a"))
        if not maior:
            tela.create_text(largura / 2, 60, text="Nada registrado no período.", fill=cor("#57606a"), font=_FONTE)
            return
        passo = min((largura - 2 * esq) / len(valores), 80)
        pular = max(1, int(44 // passo) + 1) if passo < 44 else 1
        pico = valores.index(maior)
        for i, (rotulo, valor) in enumerate(zip(rotulos, valores)):
            x = esq + i * passo
            topo = base - 84 * valor / maior
            # A faixa inteira responde ao mouse, não só a barra (valores zero também).
            faixa = tela.create_rectangle(x, 0, x + passo, base, outline="", fill=tela["background"])
            barra = tela.create_rectangle(x + 1, topo, x + passo - 1, base, outline="", fill=cor_da_serie(0))
            for item in (faixa, barra):
                _ao_passar(tela, item, mostrar, f"{rotulo}: {_numero(valor)} {unidade}")
            if i % pular == 0:
                tela.create_text(x + passo / 2, base + 10, text=rotulo, fill=cor("#57606a"), font=_FONTE)
            if i == pico:
                centro = min(max(x + passo / 2, esq + 14), largura - esq - 14)
                tela.create_text(centro, topo - 8, text=_numero(maior), fill=cor("#24292f"), font=_FONTE)
    tela.bind("<Configure>", desenhar)
    return tela


def mapa_de_calor(pai, mapa: Dict[str, Any], mostrar: Callable[[str], None]) -> tk.Canvas:
    """Dia da semana × hora: quanto mais forte, mais vagas abriram."""
    linha_h = 20
    tela = _tela(pai, 7 * linha_h + 26)

    def desenhar(_evento=None):
        tela.delete("all")
        esq = 40
        passo = (max(tela.winfo_width(), 300) - esq - 8) / 24
        maior = max(max(linha) for linha in mapa["matriz"])
        for i, linha in enumerate(mapa["matriz"]):
            y = 4 + i * linha_h
            tela.create_text(esq - 6, y + linha_h / 2, text=mapa["dias"][i], anchor="e", fill=cor("#57606a"), font=_FONTE)
            for h, valor in enumerate(linha):
                degrau = min(5, -(-valor * 5 // maior)) if maior else 0
                fundo = _CALOR[tema._tema_atual][degrau - 1] if degrau else cor("#eaeef2")
                x = esq + h * passo
                item = tela.create_rectangle(x + 1, y + 1, x + passo - 1, y + linha_h - 1, outline="", fill=fundo)
                _ao_passar(tela, item, mostrar, f"{mapa['dias'][i]}, {h:02d}h: {valor} abertura(s) de vaga")
        for h in range(0, 24, 1 if passo >= 28 else 2 if passo >= 15 else 4):
            tela.create_text(esq + (h + 0.5) * passo, 7 * linha_h + 14, text=f"{h:02d}h", fill=cor("#57606a"), font=_FONTE)
    tela.bind("<Configure>", desenhar)
    return tela


def linhas(pai, unidade: str, mostrar: Callable[[str], None], degrau: bool = False) -> tk.Canvas:
    """Séries no tempo. `tela.atualizar([(nome, [(t, valor ou None), ...]), ...])` redesenha."""
    tela = _tela(pai, 130)
    dados: List[Tuple[str, List[Tuple[float, Optional[float]]]]] = []
    esq, topo, base = 46, 12, 108

    def limites():
        tempos = [t for _n, pontos in dados for t, _v in pontos]
        maior = max((v for _n, pontos in dados for _t, v in pontos if v is not None), default=0)
        return (min(tempos), max(tempos), maior) if tempos else (0, 0, 0)

    def desenhar(_evento=None):
        tela.delete("all")
        largura = max(tela.winfo_width(), 200)
        ini, fim, maior = limites()
        if fim <= ini:
            tela.create_text(largura / 2, 60, text="Ainda não há dados.", fill=cor("#57606a"), font=_FONTE)
            return
        maior = maior or 1
        for valor in (0, maior / 2, maior):
            y = base - (base - topo) * valor / maior
            tela.create_line(esq, y, largura - 8, y, fill=cor("#eaeef2"))
            tela.create_text(esq - 6, y, text=_numero(valor), anchor="e", fill=cor("#57606a"), font=_FONTE)
        for x, t, ancora in ((esq, ini, "w"), (largura - 8, fim, "e")):
            tela.create_text(x, base + 12, text=time.strftime("%H:%M:%S", time.localtime(t)), anchor=ancora, fill=cor("#57606a"), font=_FONTE)
        for i, (_nome, pontos) in enumerate(dados):
            trecho: List[float] = []
            for t, v in [*pontos, (fim, None)]:
                if v is None:  # sem medida naquele instante: a linha é interrompida, não inventada
                    if len(trecho) >= 4:
                        tela.create_line(*trecho, fill=cor_da_serie(i), width=2)
                    trecho = []
                    continue
                x, y = esq + (largura - 8 - esq) * (t - ini) / (fim - ini), base - (base - topo) * v / maior
                trecho += [x, trecho[-1], x, y] if degrau and trecho else [x, y]

    def passar(evento):
        ini, fim, _maior = limites()
        tela.delete("cruz")
        if fim <= ini:
            return
        largura = max(tela.winfo_width(), 200)
        x = min(max(evento.x, esq), largura - 8)
        instante = ini + (fim - ini) * (x - esq) / (largura - 8 - esq)
        tela.create_line(x, topo, x, base, fill=cor("#57606a"), tags="cruz")
        partes = []
        for nome, pontos in dados:
            lidos = [(t, v) for t, v in pontos if v is not None and (not degrau or t <= instante)]
            if lidos:
                partes.append(f"{nome} {_numero(min(lidos, key=lambda p: abs(p[0] - instante))[1])} {unidade}")
        mostrar(f"{time.strftime('%H:%M:%S', time.localtime(instante))}: " + " · ".join(partes) if partes else "")

    def atualizar(series):
        dados[:] = series
        desenhar()
    tela.atualizar = atualizar
    tela.bind("<Configure>", desenhar)
    tela.bind("<Motion>", passar)
    tela.bind("<Leave>", lambda _e: (tela.delete("cruz"), mostrar("")))
    return tela


class JanelaAoVivo(tk.Toplevel):
    """Os gráficos do Dashboard, atualizados enquanto a execução acontece."""

    def __init__(self, parent, obter_snapshot: Callable[[], Optional[Dict[str, Any]]]):
        super().__init__(parent)
        self._obter = obter_snapshot
        self.title("Gráficos da execução")
        self.transient(parent.winfo_toplevel())
        aplicar_geometria_responsiva(self, largura_ideal=820, altura_ideal=720, largura_min=520, altura_min=420)
        self._dica = "Passe o mouse para ver os valores. Atualiza sozinho."
        self.lbl = ttk.Label(self, text=self._dica, foreground=cor("#57606a"))
        self.lbl.pack(side="bottom", anchor="w", padx=16, pady=8)
        self.corpo = tornar_rolavel(self)
        self.resposta = self._grafico("Tempo de resposta do SIGAA (ms)", "ms", ("Mediana", "95º percentil"))
        self.buscas = self._grafico("Buscas por segundo", "/s")
        self.vagas = self._grafico("Vagas por disciplina", "vaga(s)", degrau=True)
        self.legenda_vagas = ttk.Frame(self.corpo)
        self.legenda_vagas.pack(fill="x", padx=16)
        self._nomes: List[str] = []
        self.erros = self._grafico("Erros", "erro(s)")
        self._titulo("Distribuição dos tempos de resposta (ms)")
        self.caixa_faixas = ttk.Frame(self.corpo)
        self.caixa_faixas.pack(fill="x", padx=16, pady=(0, 12))
        self._contagens: Optional[List[int]] = None
        self._after = None
        self.bind("<Destroy>", self._parar)
        self._atualizar()

    def _mostrar(self, texto: str) -> None:
        self.lbl.config(text=texto or self._dica)

    def _titulo(self, texto: str) -> None:
        ttk.Label(self.corpo, text=texto, font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=16, pady=(12, 4))

    def _legenda(self, pai, nomes) -> None:
        for i, nome in enumerate(nomes):
            tk.Frame(pai, width=12, height=12, background=cor_da_serie(i)).pack(side="left", padx=(0, 4))
            ttk.Label(pai, text=nome).pack(side="left", padx=(0, 14))

    def _grafico(self, titulo: str, unidade: str, legenda=(), degrau: bool = False) -> tk.Canvas:
        self._titulo(titulo)
        tela = linhas(self.corpo, unidade, self._mostrar, degrau)
        tela.pack(fill="x", padx=16)
        if legenda:
            quadro = ttk.Frame(self.corpo)
            quadro.pack(anchor="w", padx=16, pady=(4, 0))
            self._legenda(quadro, legenda)
        return tela

    def _atualizar(self) -> None:
        from app.dashboard.analise import series_grafico
        snap = self._obter()
        tel = (snap or {}).get("telemetria") or {}
        s = series_grafico(tel.get("pontos") or [])
        self.resposta.atualizar([("Mediana", list(zip(s["t"], s["p50"]))), ("95º percentil", list(zip(s["t"], s["p95"])))])
        self.buscas.atualizar([("Buscas", list(zip(s["t"], s["rps"])))])
        self.erros.atualizar([("Erros", [(t, sum(c[i] for c in s["erros"].values())) for i, t in enumerate(s["t"])])])
        ate = (snap or {}).get("fim") or time.time()
        series = [(nome, [*mudancas, (ate, mudancas[-1][1])]) for nome, mudancas in list((tel.get("vagas_series") or {}).items())[:7] if mudancas]
        self.vagas.atualizar(series)
        if [n for n, _p in series] != self._nomes:
            self._nomes = [n for n, _p in series]
            for w in self.legenda_vagas.winfo_children():
                w.destroy()
            self._legenda(self.legenda_vagas, self._nomes)
        histograma = tel.get("histograma") or {"limites_ms": [], "contagens": []}
        if histograma["contagens"] != self._contagens:
            self._contagens = histograma["contagens"]
            for w in self.caixa_faixas.winfo_children():
                w.destroy()
            lim = histograma["limites_ms"]
            faixas = [f"<{lim[0]}", *(f"{a}–{b}" for a, b in zip(lim, lim[1:])), f"≥{lim[-1]}"] if lim else []
            barras(self.caixa_faixas, faixas, self._contagens, "resposta(s)", self._mostrar).pack(fill="x")
        self._after = self.after(2000, self._atualizar)

    def _parar(self, evento) -> None:
        if evento.widget is self and self._after is not None:
            self.after_cancel(self._after)
            self._after = None
