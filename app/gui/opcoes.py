"""Desenha na interface gráfica as opções descritas em app/core/esquema.py (as mesmas da Web e do terminal)."""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk
from typing import Any, Callable, Dict, List, Tuple

from app.core.esquema import ESQUEMA, aplicar_opcoes, opcoes_da_secao, valor_opcao
from app.gui.tema import cor


class CampoNumero(tk.StringVar):
    """Número digitado pela pessoa: aceita vírgula e, quando não dá para ler, diz qual campo corrigir."""

    def __init__(self, nome: str, valor: float, inteiro: bool = True):
        super().__init__(value=str(valor))
        self._nome, self._inteiro = nome, inteiro

    def get(self):
        texto = super().get().strip()
        try:
            numero = float(texto.replace(",", "."))
        except ValueError:
            numero = math.nan
        if not math.isfinite(numero) or (self._inteiro and not numero.is_integer()):
            raise ValueError(f"{self._nome}: use um número{' inteiro' if self._inteiro else ''}"
                             + (f" (está “{texto}”)." if texto else " (o campo está vazio)."))
        return int(numero) if self._inteiro else numero


class BlocoOpcoes(ttk.Frame):
    def __init__(self, parent, obter_settings: Callable[[], Dict[str, Any]], *secoes: str, todas: bool = False):
        super().__init__(parent)
        self._settings = obter_settings
        self._opcoes = opcoes_da_secao(*secoes, todas=todas)
        self.vars: Dict[str, tk.Variable] = {}
        for o in self._opcoes:
            if o.tipo == "bool":
                var: tk.Variable = tk.BooleanVar(self)
                ttk.Checkbutton(self, text=o.rotulo, variable=var).pack(anchor="w", pady=(4, 0))
            else:
                var = tk.StringVar(self)
                linha = ttk.Frame(self)
                linha.pack(anchor="w", pady=(6, 0))
                ttk.Label(linha, text=f"{o.rotulo}:").pack(side="left", padx=(0, 8))
                if o.tipo == "escolha":
                    ttk.Combobox(linha, textvariable=var, values=[r for _c, r in o.escolhas], state="readonly", width=22).pack(side="left")
                elif o.tipo in ("hora", "texto"):
                    ttk.Entry(linha, textvariable=var, width=7 if o.tipo == "hora" else 20).pack(side="left")
                else:
                    ttk.Spinbox(linha, from_=ESQUEMA[o.chave].minimo, to=ESQUEMA[o.chave].maximo, textvariable=var, width=7).pack(side="left")
            if o.ajuda:
                ttk.Label(self, text=o.ajuda, foreground=cor("#666"), wraplength=600, justify="left").pack(anchor="w", padx=(22 if o.tipo == "bool" else 0, 0))
            self.vars[o.chave] = var
        self.recarregar()

    def recarregar(self) -> None:
        for o in self._opcoes:
            valor = valor_opcao(self._settings(), o.chave)
            self.vars[o.chave].set(dict(o.escolhas).get(valor, valor) if o.tipo == "escolha" else valor)

    def aplicar(self, settings: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
        """Devolve (novas configurações, problemas); com problemas, nada deve ser gravado."""
        valores = {}
        for o in self._opcoes:
            valor = self.vars[o.chave].get()
            valores[o.chave] = next((c for c, r in o.escolhas if r == valor), valor) if o.tipo == "escolha" else valor
        return aplicar_opcoes(settings, valores)
