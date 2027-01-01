"""Linha do tempo de uma execução na interface gráfica (a mesma da Interface Web)."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any, Callable

from app.dashboard.linha_do_tempo import CATEGORIAS_LINHA, PERIODOS, filtrar, linha_do_tempo, tentativas_da_execucao, texto_etapas
from app.gui.responsive import aplicar_geometria_responsiva
from app.gui.tema import cor
from app.utils.paths import caminho

TODAS = "Todos os eventos"
CORES = {"aviso": "#9a6700", "erro": "#cf222e", "destaque": "#1a7f37"}


class JanelaLinhaDoTempo(tk.Toplevel):
    def __init__(self, parent, obter_motor: Callable[[], Any]):
        super().__init__(parent)
        self._obter_motor = obter_motor
        self.title("Linha do tempo da execução")
        self.transient(parent.winfo_toplevel())
        aplicar_geometria_responsiva(self, largura_ideal=900, altura_ideal=600, largura_min=560, altura_min=400)
        filtros = ttk.Frame(self)
        filtros.pack(fill="x", padx=16, pady=(14, 8))
        self.cb_execucao = self._lista(filtros, "Execução:", [], 24, self.recarregar)
        self.cb_tipo = self._lista(filtros, "Mostrar:", [TODAS, *CATEGORIAS_LINHA.values()], 22, self._mostrar)
        self.cb_periodo = self._lista(filtros, "Período:", list(PERIODOS), 14, self._mostrar)
        ttk.Button(filtros, text="🔄 Atualizar", command=self.recarregar).pack(side="left")
        self.lbl = ttk.Label(self, text="", foreground=cor("#57606a"), wraplength=860, justify="left")
        self.lbl.pack(side="bottom", anchor="w", padx=16, pady=(8, 14))
        quadro = ttk.Frame(self)
        quadro.pack(fill="both", expand=True, padx=16)
        self.tree = ttk.Treeview(quadro, columns=("hora", "evento", "detalhe", "worker"), show="headings")
        for coluna, titulo, largura, estica in (("hora", "Hora", 130, False), ("evento", "O que aconteceu", 240, True),
                                                ("detalhe", "Detalhe", 380, True), ("worker", "Worker", 70, False)):
            self.tree.heading(coluna, text=titulo)
            self.tree.column(coluna, width=largura, stretch=estica)
        barra = ttk.Scrollbar(quadro, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        for nivel, tom in CORES.items():
            self.tree.tag_configure(nivel, foreground=cor(tom))
        self.tree.bind("<<TreeviewSelect>>", self._detalhar)
        self.recarregar()

    def _lista(self, pai, rotulo, valores, largura, comando) -> ttk.Combobox:
        ttk.Label(pai, text=rotulo).pack(side="left", padx=(0, 4))
        cb = ttk.Combobox(pai, values=valores, width=largura, state="readonly")
        cb.pack(side="left", padx=(0, 12))
        if valores:
            cb.current(0)
        cb.bind("<<ComboboxSelected>>", lambda _e: comando())
        return cb

    def recarregar(self) -> None:
        self.dados = linha_do_tempo(caminho("data", "sigaa_sniper_audit.json"), self.cb_execucao.get() or None)
        self.tentativas = tentativas_da_execucao(self.dados["execucao_id"], self._obter_motor())
        self.cb_execucao.config(values=self.dados["execucoes"])
        self.cb_execucao.set(self.dados["execucao_id"] or "")
        self._mostrar()

    def _mostrar(self) -> None:
        todos = self.dados["itens"]
        tipo = next((c for c, rotulo in CATEGORIAS_LINHA.items() if rotulo == self.cb_tipo.get()), "")
        self.itens = filtrar(todos, tipo, PERIODOS[self.cb_periodo.get()])
        self.tree.delete(*self.tree.get_children())
        for n, i in enumerate(self.itens):
            vezes = f" ×{i['quantidade']}" if i["quantidade"] > 1 else ""
            self.tree.insert("", "end", iid=str(n), tags=(i["nivel"],), values=(
                i["hora"] + (f"–{i['hora_fim']}" if i["hora_fim"] else ""), i["titulo"] + vezes, " ".join(i["detalhe"].split()),
                "" if i["worker"] == "MAIN" else i["worker"]))
        if self.itens:
            self.tree.see(str(len(self.itens) - 1))
        self.lbl.config(text=f"{len(self.itens)} de {len(todos)} evento(s). As buscas sem vaga ficam de fora. Selecione um evento para ler inteiro."
                        if todos else "Nenhum evento marcante ainda. Inicie uma execução: início, logins, vagas, tentativas e erros aparecem aqui.")

    def _detalhar(self, _evento=None) -> None:
        sel = self.tree.selection()
        if sel:
            i = self.itens[int(sel[0])]
            etapas = texto_etapas(self.tentativas, i["tentativa_id"])
            self.lbl.config(text=f"{i['titulo']}: {i['detalhe']}" + (f"\nEtapas: {etapas}" if etapas else ""))
