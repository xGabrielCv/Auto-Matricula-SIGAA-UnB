"""
Telas acadêmicas da Interface Gráfica Tkinter (Catálogo, Planejamento, Minha Matrícula e Desempenho).

Paridade funcional completa com a Interface Web e o Terminal, usando exatamente os
mesmos módulos `app/core/*`, validações, isolamento Demo/DRY RUN/Real e segurança
transacional.
"""
from __future__ import annotations

import asyncio
import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from app.core import benchmarks as bench_mod
from app.gui.responsive import na_tela
from app.core import calendario as cal_mod
from app.core import catalogo as cat_mod
from app.core import minha_matricula as mat_mod
from app.core import operacoes_academicas as ops_mod
from app.core import planejador as plan_mod
from app.core.config import Disciplina, salvar_disciplinas, salvar_settings
from app.core.resource_monitor import obter_monitor_recursos
from app.core.textos import (
    TEXTO_AJUDA_CALENDARIO,
    TEXTO_AJUDA_CATALOGO,
    TEXTO_AJUDA_DESEMPENHO,
    TEXTO_AJUDA_MINHA_MATRICULA,
    TEXTO_AJUDA_OPERACOES_ACADEMICAS,
    TEXTO_AJUDA_PLANEJAMENTO,
)


class TelaCatalogo(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=14)
        self.app = app
        self._itens = []
        self._stop_cat = threading.Event()
        self._th_cat = None

        topo = ttk.Frame(self)
        topo.pack(fill="x", pady=(0, 8))
        ttk.Label(topo, text="🔎 Catálogo Acadêmico UnB", font=("Segoe UI", 13, "bold")).pack(side="left")
        ttk.Button(topo, text="?", width=3, command=lambda: messagebox.showinfo("Ajuda — Catálogo", TEXTO_AJUDA_CATALOGO)).pack(side="right")
        ttk.Button(topo, text="🧹 Limpar Demo", command=self._limpar_demo).pack(side="right", padx=(0, 6))
        ttk.Button(topo, text="🎓 Demo Offline", command=self._demo).pack(side="right", padx=(0, 6))
        self.btn_cancelar = ttk.Button(topo, text="⏹️ Cancelar", command=self._cancelar_atualizacao, state="disabled")
        self.btn_cancelar.pack(side="right", padx=(0, 6))
        self.btn_atualizar = ttk.Button(topo, text="↻ Atualizar SIGAA (Público)", command=self._atualizar_sigaa)
        self.btn_atualizar.pack(side="right", padx=(0, 6))

        self.lbl_status = ttk.Label(self, text="Carregando catálogo local...")
        self.lbl_status.pack(anchor="w", pady=(0, 4))
        self.prog = ttk.Progressbar(self, mode="determinate", maximum=100)

        barra = ttk.Frame(self)
        barra.pack(fill="x", pady=(0, 8))
        self.var_q = tk.StringVar()
        ttk.Label(barra, text="Busca:").pack(side="left")
        ent_q = ttk.Entry(barra, textvariable=self.var_q, width=26)
        ent_q.pack(side="left", padx=(4, 8))
        ent_q.bind("<Return>", lambda _e: self.recarregar())

        ttk.Label(barra, text="Turno:").pack(side="left")
        self.var_turno = tk.StringVar(value="")
        ttk.Combobox(barra, textvariable=self.var_turno, values=("", "M", "T", "N"), width=4, state="readonly").pack(side="left", padx=(4, 8))

        self.var_com_vagas = tk.BooleanVar(value=False)
        ttk.Checkbutton(barra, text="Com vagas (cache)", variable=self.var_com_vagas, command=self.recarregar).pack(side="left", padx=(0, 8))

        ttk.Button(barra, text="🔍 Buscar", command=self.recarregar).pack(side="left", padx=(0, 6))
        ttk.Button(barra, text="➕ Monitorar", command=self._adicionar).pack(side="left", padx=(0, 6))
        ttk.Button(barra, text="🗓️ Enviar ao Planejador", command=self._enviar_planejador).pack(side="left")

        cols = ("codigo", "turma", "periodo", "nome", "professor", "horario", "campus", "vagas")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", height=16, selectmode="extended")
        for c, tit, w in [
            ("codigo", "Código", 80), ("turma", "Turma", 50), ("periodo", "Sem.", 58),
            ("nome", "Disciplina", 210), ("professor", "Professor", 145),
            ("horario", "Horário", 105), ("campus", "Campus", 110), ("vagas", "Vagas (cache)", 85),
        ]:
            self.tree.heading(c, text=tit)
            self.tree.column(c, width=w)
        scroll = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.recarregar()

    def encerrar_tarefas(self):
        self._stop_cat.set()

    def recarregar(self):
        r = cat_mod.buscar_catalogo(
            q=self.var_q.get().strip(),
            turno=self.var_turno.get().strip(),
            apenas_com_vagas=self.var_com_vagas.get(),
            limite=150,
        )
        st = r["status"]
        self._itens = r["itens"]
        aviso_demo = " · [CONTÉM DADOS DEMO]" if st.get("contem_demo") else ""
        aviso_old = " · DADOS ANTIGOS" if st.get("obsoleto") and st.get("total_turmas") else ""
        self.lbl_status.config(
            text=(
                f"{st['total_turmas']} turmas ({r['total']} no filtro) · Vigente: {st['semestre_vigente']} · "
                f"Atualizado: {st['ultima_atualizacao'] or 'nunca'}{aviso_old}{aviso_demo} · Vagas em cache"
            )
        )
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        for i, t in enumerate(self._itens):
            tag_demo = " [DEMO]" if t.get("eh_demo") else ""
            self.tree.insert("", "end", iid=str(i), values=(
                t["codigo"], t["turma"], t["periodo"], t["nome"] + tag_demo,
                t["professor"], t["horario"], t["campus"],
                f"{t['vagas_disponiveis']}/{t['vagas_ofertadas']}",
            ))

    def _demo(self):
        res = cat_mod.popular_catalogo_demo()
        messagebox.showinfo("Catálogo Demo", f"{res['turmas_salvas']} turmas simuladas carregadas no cache local.")
        self.recarregar()

    def _limpar_demo(self):
        n = cat_mod.limpar_demo_catalogo()
        messagebox.showinfo("Catálogo", f"{n} turma(s) de demonstração removida(s) preservando turmas reais.")
        self.recarregar()

    def _atualizar_sigaa(self):
        if self._th_cat and self._th_cat.is_alive():
            messagebox.showinfo("Catálogo", "Já existe uma atualização em andamento.")
            return
        deptos = sorted({d.departamento for d in self.app.disciplinas if d.departamento > 0}) or [508, 518, 673]
        self._stop_cat.clear()
        self.btn_atualizar.config(state="disabled")
        self.btn_cancelar.config(state="normal")
        self.prog.pack(fill="x", pady=(0, 6), before=self.tree)
        self.prog["value"] = 5

        def _bg():
            def on_prog(p):
                pct = int((p.get("atual", 0) / max(1, p.get("total", 1))) * 100)
                txt = f"Atualizando ({p.get('atual')}/{p.get('total')}): {p.get('departamento_nome') or p.get('etapa')} · {p.get('turmas_salvas', 0)} turmas..."
                na_tela(self, lambda: (self.prog.configure(value=pct), self.lbl_status.configure(text=txt)))
            try:
                res = asyncio.run(cat_mod.atualizar_catalogo_sigaa(deptos, on_progresso=on_prog, stop_event=self._stop_cat))
                msg = f"Atualização finalizada: {res['turmas_salvas']} turma(s) em {res['departamentos_atualizados']}/{res['departamentos_solicitados']} depto(s)."
                if res.get("cancelado"):
                    msg = "Atualização cancelada; dados já salvos foram preservados."
                na_tela(self, lambda: self._fim_atualizacao(msg))
            except Exception as e:
                na_tela(self, lambda e=e: self._fim_atualizacao(f"Erro ao atualizar catálogo: {e}"))

        self._th_cat = threading.Thread(target=_bg, name="GuiCatalogo", daemon=True)
        self._th_cat.start()

    def _cancelar_atualizacao(self):
        self._stop_cat.set()

    def _fim_atualizacao(self, msg: str):
        self.btn_atualizar.config(state="normal")
        self.btn_cancelar.config(state="disabled")
        self.prog.pack_forget()
        self.recarregar()
        messagebox.showinfo("Catálogo Acadêmico", msg)

    def _adicionar(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showwarning("Catálogo", "Selecione ao menos uma turma na tabela.")
            return
        existentes = {d.chave() for d in self.app.disciplinas}
        add = 0
        for iid in sel:
            t = self._itens[int(iid)]
            chave = f"{t['codigo']}-{t['turma']}"
            if chave in existentes or int(t.get("departamento_id") or 0) <= 0:
                continue
            self.app.disciplinas.append(Disciplina(
                codigo=t["codigo"], turma=t["turma"], departamento=int(t["departamento_id"]),
                professor=t.get("professor", ""), nome=t.get("nome", ""), horario=t.get("horario", ""),
                local=t.get("local", ""), creditos=int(t.get("creditos") or 4), periodo=t.get("periodo", ""),
            ))
            existentes.add(chave)
            add += 1
        if add:
            salvar_disciplinas(self.app.disciplinas)
            self.app.recarregar_telas()
        messagebox.showinfo("Catálogo", f"{add} turma(s) adicionada(s) ao monitoramento.")

    def _enviar_planejador(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showwarning("Catálogo", "Selecione ao menos uma turma para enviar ao Planejador.")
            return
        planos = plan_mod.carregar_planos()
        plano = planos[0] if planos else {"nome": "Plano do Catálogo", "periodo": cat_mod.semestres_referencia()["vigente"], "itens": [], "preferencias": {}}
        por_cod = {it["codigo"]: it for it in (plano.get("itens") or [])}
        novas = 0
        for iid in sel:
            t = self._itens[int(iid)]
            cod = t["codigo"]
            if cod not in por_cod:
                por_cod[cod] = {
                    "codigo": cod, "nome": t.get("nome", cod), "departamento_id": int(t.get("departamento_id") or 0),
                    "turmas_principais": [t["turma"]], "turmas_alternativas": [], "prioridade": "normal",
                    "obrigatoria": False, "creditos": int(t.get("creditos") or 4),
                    "prerequisitos": t.get("prerequisitos", ""), "corequisitos": t.get("corequisitos", ""),
                }
                novas += 1
            elif t["turma"] not in por_cod[cod]["turmas_principais"]:
                por_cod[cod]["turmas_principais"].append(t["turma"])
        plano["itens"] = list(por_cod.values())
        salvo = plan_mod.salvar_plano(plano)
        self.app.recarregar_telas()
        messagebox.showinfo("Planejador", f"{novas} disciplina(s) enviada(s) para o plano '{salvo['nome']}'.")


class TelaPlanejamento(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=14)
        self.app = app
        self._planos = []
        self._plano_atual = None
        self._ultima_solucao = None

        topo = ttk.Frame(self)
        topo.pack(fill="x", pady=(0, 8))
        ttk.Label(topo, text="🗓️ Planejamento Acadêmico Integrado", font=("Segoe UI", 13, "bold")).pack(side="left")
        ttk.Button(topo, text="?", width=3, command=lambda: messagebox.showinfo("Ajuda — Planejamento", TEXTO_AJUDA_PLANEJAMENTO)).pack(side="right")

        barra_plan = ttk.Frame(self)
        barra_plan.pack(fill="x", pady=(0, 8))
        ttk.Label(barra_plan, text="Plano:").pack(side="left")
        self.var_plano_sel = tk.StringVar()
        self.cmb_plano = ttk.Combobox(barra_plan, textvariable=self.var_plano_sel, width=28, state="readonly")
        self.cmb_plano.pack(side="left", padx=(4, 6))
        self.cmb_plano.bind("<<ComboboxSelected>>", lambda _e: self._ao_selecionar_plano())
        ttk.Button(barra_plan, text="➕ Novo", command=self._novo).pack(side="left", padx=(0, 4))
        ttk.Button(barra_plan, text="📋 Duplicar", command=self._duplicar).pack(side="left", padx=(0, 4))
        ttk.Button(barra_plan, text="⬇️ Exportar", command=self._exportar).pack(side="left", padx=(0, 4))
        ttk.Button(barra_plan, text="⬆️ Importar", command=self._importar).pack(side="left", padx=(0, 4))
        ttk.Button(barra_plan, text="🗑️ Remover", command=self._remover).pack(side="left")

        form = ttk.Frame(self)
        form.pack(fill="x", pady=(0, 6))
        ttk.Label(form, text="Nome:").pack(side="left")
        self.var_nome = tk.StringVar()
        ttk.Entry(form, textvariable=self.var_nome, width=22).pack(side="left", padx=(4, 8))
        ttk.Label(form, text="Semestre:").pack(side="left")
        self.var_periodo = tk.StringVar()
        ttk.Entry(form, textvariable=self.var_periodo, width=8).pack(side="left", padx=(4, 8))
        ttk.Label(form, text="Máx. créd.:").pack(side="left")
        self.var_max_cred = tk.StringVar(value="28")
        ttk.Entry(form, textvariable=self.var_max_cred, width=5).pack(side="left", padx=(4, 8))
        self.var_min_dias = tk.BooleanVar(value=True)
        self.var_min_jan = tk.BooleanVar(value=True)
        self.var_pre = tk.BooleanVar(value=True)
        ttk.Checkbutton(form, text="Min. dias", variable=self.var_min_dias).pack(side="left", padx=2)
        ttk.Checkbutton(form, text="Min. janelas", variable=self.var_min_jan).pack(side="left", padx=2)
        ttk.Checkbutton(form, text="Pré-req.", variable=self.var_pre).pack(side="left", padx=2)
        ttk.Button(form, text="⚙️ Mais preferências", command=self._preferencias).pack(side="left", padx=(6, 0))

        barra_add = ttk.Frame(self)
        barra_add.pack(fill="x", pady=(0, 6))
        self.var_cod = tk.StringVar()
        self.var_tur = tk.StringVar()
        self.var_prio = tk.StringVar(value="normal")
        self.var_obrig = tk.BooleanVar(value=False)
        ttk.Label(barra_add, text="Código:").pack(side="left")
        ttk.Entry(barra_add, textvariable=self.var_cod, width=10).pack(side="left", padx=(4, 6))
        ttk.Label(barra_add, text="Turmas (ex: 01,02):").pack(side="left")
        ttk.Entry(barra_add, textvariable=self.var_tur, width=10).pack(side="left", padx=(4, 6))
        ttk.Combobox(barra_add, textvariable=self.var_prio, values=("alta", "normal", "baixa"), width=8, state="readonly").pack(side="left", padx=(0, 6))
        ttk.Checkbutton(barra_add, text="Obrigatória", variable=self.var_obrig).pack(side="left", padx=(0, 6))
        ttk.Button(barra_add, text="➕ Adicionar item", command=self._add_item).pack(side="left", padx=(0, 6))
        ttk.Button(barra_add, text="➖ Remover item", command=self._rem_item).pack(side="left")

        acoes = ttk.Frame(self)
        acoes.pack(fill="x", pady=(0, 6))
        ttk.Button(acoes, text="💾 Salvar plano", command=self._salvar).pack(side="left", padx=(0, 6))
        ttk.Button(acoes, text="⚡ Otimizar localmente", command=self._otimizar).pack(side="left", padx=(0, 6))
        ttk.Button(acoes, text="🚀 Enviar ao monitoramento", command=self._aplicar_motor).pack(side="left")

        corpo = ttk.PanedWindow(self, orient="horizontal")
        corpo.pack(fill="both", expand=True)

        self.tree_itens = ttk.Treeview(corpo, columns=("codigo", "turmas", "prioridade", "obrig"), show="headings", height=12)
        for c, tit, w in [("codigo", "Código", 85), ("turmas", "Turmas", 110), ("prioridade", "Prior.", 65), ("obrig", "Obrig.", 55)]:
            self.tree_itens.heading(c, text=tit)
            self.tree_itens.column(c, width=w)
        corpo.add(self.tree_itens, weight=1)

        self.txt = tk.Text(corpo, wrap="word", height=14)
        corpo.add(self.txt, weight=2)
        self.recarregar()

    def _carregar_no_form(self, p):
        self._plano_atual = dict(p)
        self._plano_atual["itens"] = list(p.get("itens") or [])
        pr = p.get("preferencias") or {}
        self.var_nome.set(p.get("nome", "Plano A"))
        self.var_periodo.set(p.get("periodo", cat_mod.semestres_referencia()["vigente"]))
        self.var_max_cred.set(str(pr.get("carga_max_creditos", 28)))
        self.var_min_dias.set(pr.get("minimizar_dias", True))
        self.var_min_jan.set(pr.get("minimizar_janelas", True))
        self.var_pre.set(pr.get("respeitar_prerequisitos", True))
        self._render_itens()

    def _render_itens(self):
        for iid in self.tree_itens.get_children():
            self.tree_itens.delete(iid)
        for idx, it in enumerate((self._plano_atual or {}).get("itens") or []):
            turs = ", ".join(list(it.get("turmas_principais") or []) + [f"{t}(alt)" for t in (it.get("turmas_alternativas") or [])]) or "Todas"
            self.tree_itens.insert("", "end", iid=str(idx), values=(it["codigo"], turs, it.get("prioridade", "normal"), "Sim" if it.get("obrigatoria") else "Não"))

    def recarregar(self):
        self._planos = plan_mod.carregar_planos()
        nomes = [f"{p['nome']} ({p['periodo']})" for p in self._planos]
        self.cmb_plano["values"] = nomes
        if self._planos:
            idx = 0
            if self._plano_atual and self._plano_atual.get("id"):
                for i, p in enumerate(self._planos):
                    if p["id"] == self._plano_atual["id"]:
                        idx = i
                        break
            self.cmb_plano.current(idx)
            self._carregar_no_form(self._planos[idx])
        else:
            self.var_plano_sel.set("")
            self._carregar_no_form({"nome": "Plano A", "periodo": cat_mod.semestres_referencia()["vigente"], "itens": [], "preferencias": {}})

    def _ao_selecionar_plano(self):
        idx = self.cmb_plano.current()
        if 0 <= idx < len(self._planos):
            self._carregar_no_form(self._planos[idx])

    def _coletar(self):
        p = dict(self._plano_atual or {})
        try:
            max_c = int(self.var_max_cred.get() or 28)
        except ValueError:
            max_c = 28
        p["nome"] = self.var_nome.get().strip() or "Plano de Matrícula"
        p["periodo"] = self.var_periodo.get().strip() or cat_mod.semestres_referencia()["vigente"]
        p["preferencias"] = {
            **(p.get("preferencias") or {}),
            "carga_max_creditos": max_c,
            "minimizar_dias": self.var_min_dias.get(),
            "minimizar_janelas": self.var_min_jan.get(),
            "respeitar_prerequisitos": self.var_pre.get(),
        }
        return p

    def _preferencias(self):
        janela = tk.Toplevel(self)
        janela.title("Preferências do plano")
        janela.transient(self.winfo_toplevel())
        ttk.Label(janela, text="Separe por vírgula. Em branco, não há restrição.", foreground="#666").pack(anchor="w", padx=12, pady=(12, 4))
        atuais = self._plano_atual.get("preferencias") or {}
        campos = {}
        for chave, rotulo in plan_mod.PREFERENCIAS_EM_LISTA.items():
            ttk.Label(janela, text=rotulo).pack(anchor="w", padx=12, pady=(6, 0))
            campos[chave] = tk.StringVar(janela, value=", ".join(atuais.get(chave) or []))
            ttk.Entry(janela, textvariable=campos[chave], width=58).pack(anchor="w", padx=12)

        def aplicar():
            self._plano_atual["preferencias"] = {**atuais, **{c: plan_mod.lista_de_texto(v.get()) for c, v in campos.items()}}
            janela.destroy()
        ttk.Label(janela, text="Para guardar no arquivo, clique depois em Salvar plano.", foreground="#666").pack(anchor="w", padx=12, pady=(8, 0))
        ttk.Button(janela, text="Usar neste plano", command=aplicar).pack(anchor="e", padx=12, pady=12)

    def _novo(self):
        self._carregar_no_form({"nome": f"Plano {len(self._planos) + 1}", "periodo": cat_mod.semestres_referencia()["vigente"], "itens": [], "preferencias": {}})

    def _add_item(self):
        cod = self.var_cod.get().strip().upper()
        if not cod:
            return
        turs = [t.strip() for t in self.var_tur.get().split(",") if t.strip()]
        itens = [it for it in (self._plano_atual.get("itens") or []) if it["codigo"] != cod]
        itens.append({
            "codigo": cod, "nome": cod, "departamento_id": 0,
            "turmas_principais": turs[:1], "turmas_alternativas": turs[1:],
            "prioridade": self.var_prio.get(), "obrigatoria": self.var_obrig.get(), "creditos": 4,
        })
        self._plano_atual["itens"] = itens
        self.var_cod.set("")
        self.var_tur.set("")
        self._render_itens()

    def _rem_item(self):
        sel = self.tree_itens.selection()
        if not sel:
            return
        idxs = sorted((int(i) for i in sel), reverse=True)
        for i in idxs:
            if 0 <= i < len(self._plano_atual["itens"]):
                self._plano_atual["itens"].pop(i)
        self._render_itens()

    def _salvar(self):
        try:
            salvo = plan_mod.salvar_plano(self._coletar())
            self._plano_atual = salvo
            self.recarregar()
            messagebox.showinfo("Planejamento", f"Plano '{salvo['nome']}' salvo.")
        except ValueError as e:
            messagebox.showerror("Planejamento", str(e))

    def _duplicar(self):
        if not self._plano_atual or not self._plano_atual.get("id"):
            messagebox.showwarning("Planejamento", "Salve o plano antes de duplicar.")
            return
        try:
            copia = plan_mod.duplicar_plano(self._plano_atual["id"])
            self._plano_atual = copia
            self.recarregar()
            messagebox.showinfo("Planejamento", f"Plano duplicado como '{copia['nome']}'.")
        except ValueError as e:
            messagebox.showerror("Planejamento", str(e))

    def _remover(self):
        if not self._plano_atual or not self._plano_atual.get("id"):
            return
        if not messagebox.askyesno("Remover plano", f"Remover o plano '{self._plano_atual['nome']}'?"):
            return
        plan_mod.remover_plano(self._plano_atual["id"])
        self._plano_atual = None
        self.recarregar()

    def _exportar(self):
        if not self._plano_atual or not self._plano_atual.get("id"):
            messagebox.showwarning("Planejamento", "Salve o plano antes de exportar.")
            return
        arq = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("JSON", "*.json")], initialfile=f"plano_{self._plano_atual['id']}.json")
        if not arq:
            return
        with open(arq, "w", encoding="utf-8") as f:
            f.write(plan_mod.exportar_plano_json(self._plano_atual["id"]))
        messagebox.showinfo("Exportar plano", f"Plano exportado para {arq}")

    def _importar(self):
        arq = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
        if not arq:
            return
        try:
            with open(arq, "r", encoding="utf-8") as f:
                salvo = plan_mod.importar_plano_json(f.read())
            self._plano_atual = salvo
            self.recarregar()
            messagebox.showinfo("Importar plano", f"Plano '{salvo['nome']}' importado com sucesso.")
        except (OSError, ValueError) as e:
            messagebox.showerror("Importar plano", str(e))

    def _otimizar(self):
        snap = mat_mod.carregar_snapshot()
        res = plan_mod.otimizar_plano(self._coletar(), grade_fixa=snap.get("disciplinas") or (), cumpridas=snap.get("cumpridas") or ())
        self._ultima_solucao = res["solucoes"][0] if res["solucoes"] else None
        self.txt.delete("1.0", "end")
        est = res["estatisticas"]
        tipo_busca = "busca exata" if est.get("exata") else f"aproximada (limite: {est.get('motivo_truncamento')})"
        self.txt.insert("end", f"Otimização local ({tipo_busca}) em {est['tempo_ms']} ms ({est['nos_explorados']} nós):\n\n")
        for c in res.get("conflitos_obrigatorias") or []:
            self.txt.insert("end", f"❌ {c}\n")
        for cod, mot in (res.get("bloqueadas") or {}).items():
            self.txt.insert("end", f"⚠️ {cod}: {mot}\n")
        if res.get("conflitos_obrigatorias") or res.get("bloqueadas"):
            self.txt.insert("end", "\n")
        for i, sol in enumerate(res["solucoes"], start=1):
            m = sol["metricas"]
            self.txt.insert("end", f"Opção #{i} — {len(sol['escolhidas'])} disc., {sol['creditos_planejados']} créd., {m['dias_campus']} dias, {m['janelas_min']} min janelas:\n")
            for e in sol["escolhidas"]:
                self.txt.insert("end", f"  • {e['codigo']}-{e['turma']} ({e['horario_humano'] or e['horario']}) — {e['professor']}\n")
            if sol.get("fora"):
                self.txt.insert("end", "  Deixadas de fora: " + "; ".join(f"{c} ({sol['motivos_fora'].get(c, '—')})" for c in sol["fora"]) + "\n")
            self.txt.insert("end", "\n")

    def _aplicar_motor(self):
        salvo = plan_mod.salvar_plano(self._coletar())
        self._plano_atual = salvo
        snap = mat_mod.carregar_snapshot()
        conv = plan_mod.converter_plano_para_motor(salvo, solucao_escolhida=self._ultima_solucao, matriculadas=snap.get("disciplinas") or ())
        novas = conv["disciplinas"]
        if not novas:
            messagebox.showwarning("Aplicar plano", "Nenhuma disciplina nova para adicionar.\n" + "\n".join(conv.get("avisos") or []))
            return
        resumo = ", ".join(d.chave() for d in novas[:8])
        if not messagebox.askyesno("Aplicar plano ao monitoramento", f"Adicionar {len(novas)} turma(s) ({resumo}) ao monitoramento?\n\nNenhuma execução será iniciada automaticamente."):
            return
        existentes = {d.chave() for d in self.app.disciplinas}
        add = 0
        for d in novas:
            if d.chave() not in existentes:
                self.app.disciplinas.append(d)
                existentes.add(d.chave())
                add += 1
        if add:
            salvar_disciplinas(self.app.disciplinas)
            self.app.recarregar_telas()
        messagebox.showinfo("Planejamento", f"{add} turma(s) adicionada(s) ao monitoramento.")


class TelaMinhaMatricula(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=14)
        self.app = app
        self._ops = []

        topo = ttk.Frame(self)
        topo.pack(fill="x", pady=(0, 8))
        ttk.Label(topo, text="🎓 Minha Matrícula, Operações & Calendário", font=("Segoe UI", 13, "bold")).pack(side="left")
        ttk.Button(
            topo, text="?", width=3,
            command=lambda: messagebox.showinfo(
                "Ajuda — Minha Matrícula",
                TEXTO_AJUDA_MINHA_MATRICULA + "\n\n" + TEXTO_AJUDA_OPERACOES_ACADEMICAS + "\n\n" + TEXTO_AJUDA_CALENDARIO,
            ),
        ).pack(side="right")

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True)

        self._montar_aba_grade()
        self._montar_aba_operacoes()
        self._montar_aba_calendario()
        self.recarregar()

    def _montar_aba_grade(self):
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text="Matrículas & Grade")

        acoes = ttk.Frame(tab)
        acoes.pack(fill="x", pady=(0, 6))
        ttk.Button(acoes, text="↻ Sincronizar SIGAA (Real)", command=self._sync_real).pack(side="left", padx=(0, 6))
        ttk.Button(acoes, text="🎓 Carregar Demo", command=self._demo).pack(side="left", padx=(0, 6))
        ttk.Button(acoes, text="🧹 Limpar Demo", command=self._limpar_demo).pack(side="left", padx=(0, 6))
        ttk.Button(acoes, text="↻ Recarregar", command=self.recarregar).pack(side="left", padx=(0, 6))
        ttk.Button(acoes, text="📅 Levar para o calendário", command=self._grade_ics).pack(side="left")

        self.lbl_mat_status = ttk.Label(tab, text="")
        self.lbl_mat_status.pack(anchor="w", pady=(0, 6))

        cols = ("status", "codigo", "turma", "nome", "professor", "horario", "local", "ch")
        self.tree_mat = ttk.Treeview(tab, columns=cols, show="headings", height=7)
        for c, tit, w in [
            ("status", "Estado", 95), ("codigo", "Código", 75), ("turma", "Turma", 50),
            ("nome", "Disciplina", 190), ("professor", "Professor", 135),
            ("horario", "Horário", 125), ("local", "Local", 110), ("ch", "CH", 45),
        ]:
            self.tree_mat.heading(c, text=tit)
            self.tree_mat.column(c, width=w)
        self.tree_mat.pack(fill="x", pady=(0, 6))

        bar_cump = ttk.Frame(tab)
        bar_cump.pack(fill="x", pady=(0, 6))
        ttk.Label(bar_cump, text="Cumpridas (pré-req.):").pack(side="left")
        self.var_cumpridas = tk.StringVar()
        ttk.Entry(bar_cump, textvariable=self.var_cumpridas).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(bar_cump, text="💾 Salvar", command=self._salvar_cumpridas).pack(side="left")

        self.txt_grade = tk.Text(tab, wrap="word", height=9)
        self.txt_grade.pack(fill="both", expand=True)

    def _montar_aba_operacoes(self):
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text="Troca / Retirada / Trancamento")

        frm = ttk.LabelFrame(tab, text="Preparar Operação (DRY RUN padrão — confirmação obrigatória)", padding=8)
        frm.pack(fill="x", pady=(0, 8))

        l1 = ttk.Frame(frm)
        l1.pack(fill="x", pady=2)
        ttk.Label(l1, text="Tipo:").pack(side="left")
        self.var_op_tipo = tk.StringVar(value="troca")
        ttk.Combobox(l1, textvariable=self.var_op_tipo, values=("troca", "retirada", "trancamento"), width=13, state="readonly").pack(side="left", padx=(4, 10))
        ttk.Label(l1, text="Origem (Cód / Turma):").pack(side="left")
        self.var_op_co = tk.StringVar()
        self.var_op_to = tk.StringVar()
        ttk.Entry(l1, textvariable=self.var_op_co, width=10).pack(side="left", padx=2)
        ttk.Entry(l1, textvariable=self.var_op_to, width=5).pack(side="left", padx=(2, 10))
        ttk.Label(l1, text="Destino (Troca):").pack(side="left")
        self.var_op_cd = tk.StringVar()
        self.var_op_td = tk.StringVar()
        ttk.Entry(l1, textvariable=self.var_op_cd, width=10).pack(side="left", padx=2)
        ttk.Entry(l1, textvariable=self.var_op_td, width=5).pack(side="left", padx=2)

        l2 = ttk.Frame(frm)
        l2.pack(fill="x", pady=4)
        self.var_op_dry = tk.BooleanVar(value=True)
        self.var_op_tranc = tk.BooleanVar(value=bool((self.app.settings.get("academico") or {}).get("habilitar_trancamento_experimental", False)))
        ttk.Checkbutton(l2, text="DRY RUN (Simulação — nada enviado ao SIGAA)", variable=self.var_op_dry).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(l2, text="Habilitar trancamento experimental", variable=self.var_op_tranc, command=self._toggle_tranc).pack(side="left", padx=(0, 12))
        ttk.Button(l2, text="🛡️ Validar e preparar", command=self._preparar_op).pack(side="right")

        acoes_op = ttk.Frame(tab)
        acoes_op.pack(fill="x", pady=(0, 6))
        ttk.Button(acoes_op, text="▶️ Executar selecionada", command=self._executar_op).pack(side="left", padx=(0, 6))
        ttk.Button(acoes_op, text="✖️ Cancelar selecionada", command=self._cancelar_op).pack(side="left", padx=(0, 6))
        ttk.Button(acoes_op, text="🔄 Reconciliar com Minha Matrícula", command=self._reconciliar_op).pack(side="left")

        cols = ("id", "tipo", "alvo", "modo", "estado", "mensagem")
        self.tree_ops = ttk.Treeview(tab, columns=cols, show="headings", height=11)
        for c, tit, w in [
            ("id", "ID", 90), ("tipo", "Tipo", 85), ("alvo", "Alvo", 150),
            ("modo", "Modo", 75), ("estado", "Estado", 150), ("mensagem", "Resultado / Mensagem", 260),
        ]:
            self.tree_ops.heading(c, text=tit)
            self.tree_ops.column(c, width=w)
        self.tree_ops.pack(fill="both", expand=True)

    def _montar_aba_calendario(self):
        tab = ttk.Frame(self.nb, padding=10)
        self.nb.add(tab, text="Calendário Acadêmico UnB")
        acoes = ttk.Frame(tab)
        acoes.pack(fill="x", pady=(0, 6))
        ttk.Button(acoes, text="↻ Consultar SAA/UnB", command=self._cal_saa).pack(side="left", padx=(0, 6))
        ttk.Button(acoes, text="✅ Confirmar semestre vigente", command=self._cal_confirmar).pack(side="left", padx=(0, 6))
        ttk.Button(acoes, text="📅 Exportar .ics", command=self._cal_ics).pack(side="left")
        self.txt_cal = tk.Text(tab, wrap="word", height=18)
        self.txt_cal.pack(fill="both", expand=True)

    def _sync_real(self):
        cred = self.app.sessao.sigaa
        if not cred.usuario or not cred.senha:
            messagebox.showwarning("Minha Matrícula", "Preencha matrícula e senha na aba Credenciais para sincronizar com o SIGAA.")
            return
        def _bg():
            try:
                res = asyncio.run(mat_mod.sincronizar_com_sigaa(cred, urls=self.app.settings.get("urls")))
                na_tela(self, lambda: (self.recarregar(), messagebox.showinfo("Minha Matrícula", f"Sincronizado: {res['quantidade']} disciplina(s).")))
            except Exception as e:
                na_tela(self, lambda e=e: messagebox.showerror("Minha Matrícula", str(e)))
        threading.Thread(target=_bg, name="GuiSyncMat", daemon=True).start()

    def _demo(self):
        mat_mod.sincronizar_demo()
        self.recarregar()

    def _limpar_demo(self):
        mat_mod.limpar_demo()
        self.recarregar()

    def _salvar_cumpridas(self):
        cods = [c.strip() for c in self.var_cumpridas.get().replace(";", ",").split(",") if c.strip()]
        snap = mat_mod.salvar_cumpridas(cods)
        messagebox.showinfo("Cumpridas", f"{len(snap['cumpridas'])} disciplina(s) cumprida(s) salva(s).")
        self.recarregar()

    def _toggle_tranc(self):
        ac = dict(self.app.settings.get("academico") or {})
        ac["habilitar_trancamento_experimental"] = self.var_op_tranc.get()
        self.app.settings["academico"] = ac
        salvar_settings(self.app.settings)

    def _preparar_op(self):
        try:
            conta = mat_mod.hash_conta(self.app.sessao.sigaa.usuario)
            op = ops_mod.preparar_operacao(
                tipo=self.var_op_tipo.get(),
                codigo_origem=self.var_op_co.get(),
                turma_origem=self.var_op_to.get(),
                codigo_destino=self.var_op_cd.get(),
                turma_destino=self.var_op_td.get(),
                dry_run=self.var_op_dry.get(),
                habilitar_trancamento_experimental=self.var_op_tranc.get(),
                conta_hash=conta,
            )
            self.recarregar()
            messagebox.showinfo("Operação preparada", f"Operação {op['id']} validada e aguardando confirmação explícita.")
        except ValueError as e:
            messagebox.showerror("Validação bloqueada", str(e))

    def _op_selecionada(self):
        sel = self.tree_ops.selection()
        if not sel:
            messagebox.showwarning("Operações", "Selecione uma operação na tabela.")
            return None
        return self._ops[int(sel[0])]

    def _executar_op(self):
        op = self._op_selecionada()
        if not op:
            return
        riscos_txt = "\n".join(f"• {r}" for r in (op.get("riscos") or [])[:5])
        modo = "SIMULAÇÃO (DRY RUN)" if op["dry_run"] else "OPERAÇÃO REAL (IRREVERSÍVEL)"
        if not messagebox.askyesno(
            f"Confirmar {op['tipo'].upper()}",
            f"Confirmar {op['tipo'].upper()} de {op['codigo_origem']}-{op['turma_origem']}?\nModo: {modo}\n\nRiscos:\n{riscos_txt}",
        ):
            return
        def _bg():
            try:
                res = asyncio.run(ops_mod.executar_operacao(op["id"], confirmado=True, credenciais=self.app.sessao.sigaa, urls=self.app.settings.get("urls")))
                na_tela(self, lambda: (self.recarregar(), messagebox.showinfo("Resultado", f"[{res['estado_rotulo']}]\n{res['mensagem']}")))
            except Exception as e:
                na_tela(self, lambda e=e: messagebox.showerror("Operação acadêmica", str(e)))
        threading.Thread(target=_bg, name="GuiExecOp", daemon=True).start()

    def _cancelar_op(self):
        op = self._op_selecionada()
        if not op:
            return
        try:
            ops_mod.cancelar_operacao(op["id"])
            self.recarregar()
        except ValueError as e:
            messagebox.showerror("Cancelar", str(e))

    def _reconciliar_op(self):
        op = self._op_selecionada()
        if not op:
            return
        try:
            res = ops_mod.reconciliar_operacao(op["id"], conta_hash=mat_mod.hash_conta(self.app.sessao.sigaa.usuario))
            self.recarregar()
            messagebox.showinfo("Reconciliação", f"[{res['estado_rotulo']}]\n{res['mensagem']}")
        except ValueError as e:
            messagebox.showerror("Reconciliação", str(e))

    def _cal_saa(self):
        def _bg():
            try:
                r = cal_mod.atualizar_calendario_saa()
                na_tela(self, lambda: (self.recarregar(), messagebox.showinfo("SAA/UnB", f"Consulta concluída: {r['documentos']} documento(s), {len(r['mudancas'])} mudança(s).")))
            except Exception as e:
                na_tela(self, lambda e=e: messagebox.showerror("SAA/UnB", str(e)))
        threading.Thread(target=_bg, name="GuiCalSAA", daemon=True).start()

    def _cal_confirmar(self):
        per = cat_mod.semestres_referencia()["vigente"]
        cal_mod.confirmar_revisao_calendario(per)
        self.recarregar()
        messagebox.showinfo("Calendário", f"Datas do semestre {per} marcadas como conferidas manualmente.")

    def _grade_ics(self):
        snap = mat_mod.carregar_snapshot(conta_hash_esperada=mat_mod.hash_conta(self.app.sessao.sigaa.usuario))
        try:
            conteudo = cal_mod.exportar_grade_ics(snap["disciplinas"], snap.get("periodo"))
        except ValueError as e:
            messagebox.showwarning("Minha Matrícula", str(e))
            return
        self._salvar_ics(conteudo, "grade_de_aulas.ics")

    def _cal_ics(self):
        self._salvar_ics(cal_mod.exportar_ics(), "calendario_unb.ics")

    def _salvar_ics(self, conteudo: str, nome: str):
        arq = filedialog.asksaveasfilename(defaultextension=".ics", filetypes=[("iCalendar", "*.ics")], initialfile=nome)
        if not arq:
            return
        with open(arq, "w", encoding="utf-8", newline="") as f:
            f.write(conteudo)
        messagebox.showinfo("Calendário", f"Calendário exportado para {arq}")

    def recarregar(self):
        conta = mat_mod.hash_conta(self.app.sessao.sigaa.usuario)
        self._ops = ops_mod.listar_operacoes(50, conta_hash=conta)
        visao = mat_mod.visao_consolidada(
            disciplinas_monitoradas=self.app.disciplinas,
            operacoes_academicas=self._ops,
            conta_hash_esperada=conta,
        )
        snap = visao["snapshot"]
        tag_demo = " · [MODO DEMO — DADOS SIMULADOS]" if snap.get("simulada") else ""
        self.lbl_mat_status.config(
            text=f"Semestre {snap['periodo']} · {len(snap['disciplinas'])} disciplina(s) · {snap['carga_horaria_total']}h ({snap['creditos_total']} créd.) · Sinc: {snap['sincronizado_em'] or 'nunca'}{tag_demo}"
        )
        self.var_cumpridas.set(", ".join(snap.get("cumpridas") or []))

        for iid in self.tree_mat.get_children():
            self.tree_mat.delete(iid)
        for d in snap["disciplinas"]:
            self.tree_mat.insert("", "end", values=(
                d["status"].upper(), d["codigo"], d["turma"], d["nome"], d["professor"],
                d["horario_humano"] or d["horario"], d["local"], f"{d['carga_horaria']}h",
            ))

        self.txt_grade.delete("1.0", "end")
        conflitos = (visao["grade_completa"] or {}).get("conflitos") or []
        if conflitos:
            self.txt_grade.insert("end", "⚠️ CONFLITOS DE HORÁRIO:\n")
            for c in conflitos:
                self.txt_grade.insert("end", f"  • {c['descricao']}\n")
            self.txt_grade.insert("end", "\n")
        self.txt_grade.insert("end", "GRADE SEMANAL:\n")
        for linha in (visao["grade_completa"] or {}).get("linhas") or []:
            if linha.get("vazio"):
                continue
            partes = []
            for d_cod, d_nome in (("2", "Seg"), ("3", "Ter"), ("4", "Qua"), ("5", "Qui"), ("6", "Sex"), ("7", "Sáb")):
                itens = linha["dias"].get(d_cod) or []
                if itens:
                    partes.append(f"{d_nome}: " + ", ".join(f"{it['codigo']}-{it['turma']}({it['status']})" for it in itens))
            self.txt_grade.insert("end", f"  {linha['rotulo']} ({linha['faixa']}) -> " + " | ".join(partes) + "\n")

        for iid in self.tree_ops.get_children():
            self.tree_ops.delete(iid)
        for i, op in enumerate(self._ops):
            alvo = f"{op['codigo_origem']}-{op['turma_origem']} → {op['codigo_destino']}-{op['turma_destino']}" if op["tipo"] == "troca" else f"{op['codigo_origem']}-{op['turma_origem']}"
            self.tree_ops.insert("", "end", iid=str(i), values=(
                op["id"], op["tipo"].upper(), alvo, "DRY RUN" if op["dry_run"] else "REAL",
                op["estado_rotulo"], op["mensagem"],
            ))

        cal = cal_mod.resumo_calendario()
        self.txt_cal.delete("1.0", "end")
        self.txt_cal.insert("end", f"Semestre vigente: {cal['semestre_vigente']} | Próximo: {cal['proximo_semestre']} | {cal['fuso']}\n")
        self.txt_cal.insert("end", f"Última consulta SAA: {cal['ultima_consulta_saa'] or 'nunca'}\n\n")
        if cal["janelas_ativas"]:
            self.txt_cal.insert("end", "📌 EM ANDAMENTO AGORA:\n")
            for j in cal["janelas_ativas"]:
                self.txt_cal.insert("end", f"  • [{j['periodo']}] {j['rotulo']}: {j['intervalo_br']} ({j['procedencia_rotulo']})\n")
            self.txt_cal.insert("end", "\n")
        if cal["proximas_janelas"]:
            self.txt_cal.insert("end", "🗓️ PRÓXIMOS EVENTOS:\n")
            for j in cal["proximas_janelas"][:6]:
                self.txt_cal.insert("end", f"  • [{j['periodo']}] {j['rotulo']}: {j['intervalo_br']} (em {j['dias_restantes']} dia(s))\n")
            self.txt_cal.insert("end", "\n")
        for per, info in cal["periodos"].items():
            tag = " [VIGENTE]" if info.get("eh_vigente") else (" [PRÓXIMO]" if info.get("eh_proximo") else (" [ANTERIOR]" if info.get("semestre_passado") else ""))
            self.txt_cal.insert("end", f"── Semestre {per}{tag} ({info['procedencia_rotulo']}) ──\n")
            for j in info.get("janelas") or []:
                self.txt_cal.insert("end", f"   [{j['situacao'].upper()}] {j['rotulo']}: {j['intervalo_br']}\n")
            self.txt_cal.insert("end", "\n")


class TelaDesempenho(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=14)
        self.app = app
        self._monitor = obter_monitor_recursos()
        self._stop_bench = threading.Event()
        self._th_bench = None

        topo = ttk.Frame(self)
        topo.pack(fill="x", pady=(0, 8))
        ttk.Label(topo, text="⚡ Desempenho & Benchmarks (Simulado Local)", font=("Segoe UI", 13, "bold")).pack(side="left")
        ttk.Button(topo, text="?", width=3, command=lambda: messagebox.showinfo("Ajuda — Desempenho", TEXTO_AJUDA_DESEMPENHO)).pack(side="right")

        acoes = ttk.Frame(self)
        acoes.pack(fill="x", pady=(0, 8))
        ttk.Button(acoes, text="↻ Atualizar recursos", command=self.recarregar).pack(side="left", padx=(0, 8))
        ttk.Label(acoes, text="Perfil:").pack(side="left")
        self.var_perfil = tk.StringVar(value="rapido")
        ttk.Combobox(acoes, textvariable=self.var_perfil, values=("rapido", "padrao", "completo", "estabilidade", "longa_duracao"), width=14, state="readonly").pack(side="left", padx=(4, 6))
        self.btn_bench = ttk.Button(acoes, text="▶️ Executar Benchmark", command=self._rodar_bench)
        self.btn_bench.pack(side="left", padx=(0, 6))
        self.btn_cancel_bench = ttk.Button(acoes, text="⏹️ Cancelar", command=self._cancelar_bench, state="disabled")
        self.btn_cancel_bench.pack(side="left", padx=(0, 6))
        ttk.Button(acoes, text="⚖️ Comparar c/ v6.2.0", command=self._comparar_v62).pack(side="left", padx=(0, 6))
        ttk.Button(acoes, text="⬇️ Exportar CSV", command=self._exportar_csv).pack(side="left", padx=(0, 6))
        ttk.Button(acoes, text="🗑️ Apagar", command=self._apagar).pack(side="left")

        self.prog = ttk.Progressbar(self, mode="determinate", maximum=100)
        self.txt = tk.Text(self, wrap="word", height=22)
        self.txt.pack(fill="both", expand=True)

    def encerrar_tarefas(self):
        self._stop_bench.set()

    def recarregar(self):
        m = self._monitor.amostrar_pronto()
        app_m, sys_m, mot, arm = ({k: "—" if v is None else v for k, v in m[g].items()} for g in ("app", "sistema", "motor", "armazenamento"))
        self.txt.delete("1.0", "end")
        self.txt.insert("end", "=== 1. CONSUMO DO SIGAA SNIPER ===\n")
        self.txt.insert("end", f"  RAM atual: {app_m['ram_atual_mb']} MB | Média: {app_m['ram_media_mb']} MB | Pico: {app_m['ram_pico_mb']} MB | Cresc.: {app_m['crescimento_memoria_mb']} MB\n")
        self.txt.insert("end", f"  CPU atual: {app_m['cpu_atual_pct']}% | Média: {app_m['cpu_media_pct']}% | Pico: {app_m['cpu_pico_pct']}%\n")
        self.txt.insert("end", f"  Threads: {app_m['threads']} | PID: {m['pid']} | Medindo há {round(m['uptime_app_seg'])} s\n\n")
        self.txt.insert("end", "=== 2. CONSUMO DO COMPUTADOR ===\n")
        if m["sistema"].get("ram"):
            self.txt.insert("end", f"  RAM sistema: {sys_m['ram']['usada_mb']} / {sys_m['ram']['total_mb']} MB ({sys_m['ram']['percentual']}%) | Livre: {sys_m['ram']['disponivel_mb']} MB\n")
        self.txt.insert("end", f"  CPU total do PC: {sys_m['cpu_total_pct']}% ({m['num_cpus_logicos']} CPUs lógicos)\n\n")
        self.txt.insert("end", "=== 3. MOTOR & ARMAZENAMENTO ===\n")
        self.txt.insert("end", f"  Motor: {'EM EXECUÇÃO' if mot['em_execucao'] else 'PARADO'} | Workers: {mot['workers_ativos']}/{mot['workers_total']} | Disjuntor: {mot['disjuntor_estado']}\n")
        self.txt.insert("end", f"  Bancos: Histórico={arm['historico_mb']} MB | Catálogo={arm['catalogo_mb']} MB | Benchmarks={arm['benchmarks_mb']} MB | Logs={arm['logs_mb']} MB\n\n")
        self.txt.insert("end", "=== 4. HISTÓRICO DE BENCHMARKS (100% SIMULADO LOCAL) ===\n")
        for b in bench_mod.listar_benchmarks(limite=12):
            self.txt.insert("end", f"  • {b['criado_em_txt']} | {b['id']} | v{b['versao']} | {b['perfil']} | {b['status']} ({b['duracao_seg']}s)\n")

    def _rodar_bench(self):
        if self._th_bench and self._th_bench.is_alive():
            return
        self._stop_bench.clear()
        self.btn_bench.config(state="disabled")
        self.btn_cancel_bench.config(state="normal")
        self.prog.pack(fill="x", pady=(0, 6), before=self.txt)
        self.prog["value"] = 5
        perfil = self.var_perfil.get()

        def _bg():
            def on_prog(p):
                pct = int((p.get("atual", 0) / max(1, p.get("total", 1))) * 100)
                na_tela(self, lambda: self.prog.configure(value=pct))
            res = bench_mod.executar_benchmark(perfil=perfil, on_progresso=on_prog, stop_event=self._stop_bench)
            na_tela(self, lambda: self._fim_bench(res))

        self._th_bench = threading.Thread(target=_bg, name="GuiBench", daemon=True)
        self._th_bench.start()

    def _cancelar_bench(self):
        self._stop_bench.set()

    def _fim_bench(self, res):
        self.btn_bench.config(state="normal")
        self.btn_cancel_bench.config(state="disabled")
        self.prog.pack_forget()
        self.recarregar()
        messagebox.showinfo("Benchmark concluído", f"{res['id']} finalizado em {res['duracao_seg']}s ({res['status']}).")

    def _apagar(self):
        if messagebox.askyesno("Apagar resultados", "Apagar todos os benchmarks guardados? Isso não pode ser desfeito."):
            bench_mod.apagar_benchmarks()
            self.recarregar()

    def _comparar_v62(self):
        hist = bench_mod.listar_benchmarks(limite=1)
        if not hist:
            messagebox.showinfo("Comparação", "Execute um benchmark primeiro.")
            return
        comp = bench_mod.comparar_benchmarks("baseline-v6.2.0", hist[0]["id"])
        messagebox.showinfo("Comparação v6.2.0 vs Atual", "\n".join(bench_mod.texto_comparacao(comp)))

    def _exportar_csv(self):
        hist = bench_mod.listar_benchmarks(limite=1)
        if not hist:
            messagebox.showinfo("Exportar", "Nenhum benchmark registrado ainda.")
            return
        arq = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")], initialfile=f"benchmark_{hist[0]['id']}.csv")
        if not arq:
            return
        dados, _mime, _nome = bench_mod.exportar_benchmarks("csv", hist[0]["id"])
        with open(arq, "wb") as f:
            f.write(dados)
        messagebox.showinfo("Exportar", f"Benchmark exportado para {arq}")
