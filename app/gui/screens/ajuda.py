"""Tela de Ajuda — seções 41-42 do pedido. Lê docs/*.md locais, sem depender de internet."""
from __future__ import annotations

import os
import re
import tkinter as tk
from tkinter import ttk

from app.utils.paths import pasta_docs


_TRECHO = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\([^)]+\)|\*([^*\s][^*]*)\*")


def inserir_markdown(texto: tk.Text, linhas) -> None:
    """Mostra o guia formatado (títulos, listas, negrito, código e links) em vez dos sinais do Markdown."""
    for nome, opcoes in {
        "titulo": {"font": ("Segoe UI", 12, "bold"), "spacing1": 10, "spacing3": 6},
        "negrito": {"font": ("Segoe UI", 10, "bold")}, "italico": {"font": ("Segoe UI", 10, "italic")},
        "codigo": {"font": ("Consolas", 10)}, "bloco": {"font": ("Consolas", 10), "lmargin1": 20, "lmargin2": 20},
        "item": {"lmargin1": 12, "lmargin2": 28, "spacing3": 3},
    }.items():
        texto.tag_configure(nome, **opcoes)
    no_bloco = False
    for linha in linhas:
        linha = linha.rstrip("\r\n")
        if linha.lstrip().startswith("```"):
            no_bloco = not no_bloco
            continue
        if no_bloco:
            texto.insert("end", linha + "\n", "bloco")
            continue
        if re.fullmatch(r"\s*(-{3,}|\|[\s:|-]+\|)\s*", linha):  # régua ou separador de tabela
            continue
        base = ()
        if re.match(r"#{1,6}\s", linha):
            linha, base = linha.lstrip("#").strip(), ("titulo",)
        elif re.match(r"\s*[-*]\s", linha):
            linha, base = re.sub(r"^\s*[-*]\s+", "•  ", linha), ("item",)
        elif re.match(r"\s*\d+\.\s", linha):
            base = ("item",)
        elif linha.startswith("|"):
            linha, base = "  ·  ".join(c.strip() for c in linha.strip().strip("|").split("|")), ("item",)
        elif linha.startswith(">"):
            linha, base = linha.lstrip("> "), ("item",)
        fim = 0
        for m in _TRECHO.finditer(linha):
            texto.insert("end", linha[fim:m.start()], base)
            negrito, codigo, link, italico = m.groups()
            extra = "negrito" if negrito else "codigo" if codigo else "italico" if italico else None
            conteudo = negrito or codigo or link or italico
            texto.insert("end", conteudo.replace("`", "") if negrito else conteudo,
                         base if "titulo" in base or not extra else base + (extra,))
            fim = m.end()
        texto.insert("end", linha[fim:] + "\n", base)


class TelaAjuda(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=20)
        self.app = app
        self._construir()

    def _construir(self):
        ttk.Label(self, text="Ajuda / Guia de uso", font=("Segoe UI", 14, "bold")).pack(anchor="w")

        abas = ttk.Notebook(self)
        abas.pack(fill="both", expand=True, pady=(10, 0))

        for nome_arquivo, titulo in [("GUIA_DE_USO.md", "Guia de uso"), ("SEGURANCA.md", "Segurança e privacidade")]:
            aba = ttk.Frame(abas)
            abas.add(aba, text=titulo)
            self._carregar_texto(aba, nome_arquivo)

    def _carregar_texto(self, parent, nome_arquivo):
        caminho = os.path.join(pasta_docs(), nome_arquivo)
        scroll = ttk.Scrollbar(parent)
        scroll.pack(side="right", fill="y")
        texto_widget = tk.Text(parent, wrap="word", padx=10, pady=10, font=("Segoe UI", 10), yscrollcommand=scroll.set)
        texto_widget.pack(side="left", fill="both", expand=True)
        scroll.config(command=texto_widget.yview)

        if not os.path.exists(caminho):
            texto_widget.insert("1.0", "Arquivo de ajuda não encontrado.")
        else:
            with open(caminho, "r", encoding="utf-8") as f:
                inserir_markdown(texto_widget, f)
        texto_widget.config(state="disabled")
