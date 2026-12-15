"""
Telas v7.0 da Interface Gráfica Tkinter (Catálogo, Planejamento, Minha Matrícula e Desempenho).

Usam exatamente os mesmos módulos `app/core/*` da Interface Web e do Terminal,
mantendo consistência de validações, DRY RUN e segurança transacional.
"""
from __future__ import annotations

import asyncio
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from app.core import benchmarks as bench_mod
from app.core import calendario as cal_mod
from app.core import catalogo as cat_mod
from app.core import minha_matricula as mat_mod
from app.core import operacoes_academicas as ops_mod
from app.core import planejador as plan_mod
from app.core.config import Disciplina, salvar_disciplinas
from app.core.resource_monitor import obter_monitor_recursos
from app.core.textos import (
    TEXTO_AJUDA_CALENDARIO,
    TEXTO_AJUDA_CATALOGO,
    TEXTO_AJUDA_DESEMPENHO,
    TEXTO_AJUDA_MINHA_MATRICULA,
    TEXTO_AJUDA_PLANEJAMENTO,
)


class TelaCatalogo(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=14)
        self.app = app
        self._itens = []

        topo = ttk.Frame(self)
        topo.pack(fill="x", pady=(0, 8))
        ttk.Label(topo, text="🔎 Catálogo Acadêmico UnB", font=("Segoe UI", 13, "bold")).pack(side="left")
        ttk.Button(topo, text="?", width=3, command=lambda: messagebox.showinfo("Ajuda — Catálogo", TEXTO_AJUDA_CATALOGO)).pack(side="right")
        ttk.Button(topo, text="🎓 Demo Offline", command=self._demo).pack(side="right", padx=(0, 6))

        self.lbl_status = ttk.Label(self, text="Carregando catálogo local...")
        self.lbl_status.pack(anchor="w", pady=(0, 6))

        barra = ttk.Frame(self)
        barra.pack(fill="x", pady=(0, 8))
        self.var_q = tk.StringVar()
        ttk.Entry(barra, textvariable=self.var_q, width=36).pack(side="left", padx=(0, 6))
        ttk.Button(barra, text="Buscar", command=self.recarregar).pack(side="left", padx=(0, 6))
        ttk.Button(barra, text="➕ Adicionar selecionada ao monitoramento", command=self._adicionar).pack(side="left")

        cols = ("codigo", "turma", "nome", "professor", "horario", "vagas")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", height=16)
        for c, tit, w in [("codigo", "Código", 85), ("turma", "Turma", 55), ("nome", "Disciplina", 240),
                          ("professor", "Professor", 160), ("horario", "Horário", 120), ("vagas", "Vagas (cache)", 95)]:
            self.tree.heading(c, text=tit)
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True)
        self.recarregar()

    def recarregar(self):
        r = cat_mod.buscar_catalogo(q=self.var_q.get().strip(), limite=100)
        st = r["status"]
        self._itens = r["itens"]
        self.lbl_status.config(
            text=f"{st['total_turmas']} turmas no cache · Vigente: {st['semestre_vigente']} · Atualizado: {st['ultima_atualizacao'] or 'nunca'} (vagas em cache)"
        )
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        for i, t in enumerate(self._itens):
            self.tree.insert("", "end", iid=str(i), values=(
                t["codigo"], t["turma"], t["nome"], t["professor"], t["horario"],
                f"{t['vagas_disponiveis']}/{t['vagas_ofertadas']}",
            ))

    def _demo(self):
        res = cat_mod.popular_catalogo_demo()
        messagebox.showinfo("Catálogo Demo", f"{res['turmas_salvas']} turmas simuladas carregadas no cache local.")
        self.recarregar()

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


class TelaPlanejamento(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=14)
        self.app = app
        topo = ttk.Frame(self)
        topo.pack(fill="x", pady=(0, 8))
        ttk.Label(topo, text="🗓️ Planejamento Acadêmico Integrado", font=("Segoe UI", 13, "bold")).pack(side="left")
        ttk.Button(topo, text="?", width=3, command=lambda: messagebox.showinfo("Ajuda — Planejamento", TEXTO_AJUDA_PLANEJAMENTO)).pack(side="right")

        acoes = ttk.Frame(self)
        acoes.pack(fill="x", pady=(0, 8))
        ttk.Button(acoes, text="↻ Atualizar planos", command=self.recarregar).pack(side="left", padx=(0, 6))
        ttk.Button(acoes, text="⚡ Otimizar primeiro plano", command=self._otimizar).pack(side="left")

        self.txt = tk.Text(self, wrap="word", height=22)
        self.txt.pack(fill="both", expand=True)
        self.recarregar()

    def recarregar(self):
        planos = plan_mod.carregar_planos()
        self.txt.delete("1.0", "end")
        if not planos:
            self.txt.insert("end", "Nenhum plano salvo ainda. Crie um plano pela Interface Web ou pelo Terminal.\n")
            return
        for p in planos:
            self.txt.insert("end", f"• {p['nome']} ({p['periodo']}) — {len(p.get('itens') or [])} disciplina(s):\n")
            for it in p.get("itens") or []:
                self.txt.insert("end", f"    - {it['codigo']} (prioridade={it['prioridade']}, obrigatória={it['obrigatoria']})\n")

    def _otimizar(self):
        planos = plan_mod.carregar_planos()
        if not planos:
            messagebox.showinfo("Planejamento", "Crie um plano primeiro.")
            return
        snap = mat_mod.carregar_snapshot()
        res = plan_mod.otimizar_plano(planos[0], grade_fixa=snap.get("disciplinas") or (), cumpridas=snap.get("cumpridas") or ())
        self.txt.delete("1.0", "end")
        est = res["estatisticas"]
        self.txt.insert("end", f"Otimização local concluída em {est['tempo_ms']} ms ({est['nos_explorados']} nós):\n\n")
        for i, sol in enumerate(res["solucoes"], start=1):
            m = sol["metricas"]
            self.txt.insert("end", f"Opção #{i} — {len(sol['escolhidas'])} disc., {sol['creditos_planejados']} créd., {m['dias_campus']} dias, {m['janelas_min']} min janelas:\n")
            for e in sol["escolhidas"]:
                self.txt.insert("end", f"  • {e['codigo']}-{e['turma']} ({e['horario_humano'] or e['horario']}) — {e['professor']}\n")
            self.txt.insert("end", "\n")


class TelaMinhaMatricula(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=14)
        self.app = app
        topo = ttk.Frame(self)
        topo.pack(fill="x", pady=(0, 8))
        ttk.Label(topo, text="🎓 Minha Matrícula & Calendário", font=("Segoe UI", 13, "bold")).pack(side="left")
        ttk.Button(topo, text="?", width=3, command=lambda: messagebox.showinfo("Ajuda — Minha Matrícula", TEXTO_AJUDA_MINHA_MATRICULA + "\n\n" + TEXTO_AJUDA_CALENDARIO)).pack(side="right")

        acoes = ttk.Frame(self)
        acoes.pack(fill="x", pady=(0, 8))
        ttk.Button(acoes, text="🎓 Sincronizar Demo", command=self._demo).pack(side="left", padx=(0, 6))
        ttk.Button(acoes, text="↻ Recarregar", command=self.recarregar).pack(side="left")

        self.txt = tk.Text(self, wrap="word", height=22)
        self.txt.pack(fill="both", expand=True)
        self.recarregar()

    def _demo(self):
        mat_mod.sincronizar_demo()
        self.recarregar()

    def recarregar(self):
        visao = mat_mod.visao_consolidada(disciplinas_monitoradas=self.app.disciplinas, operacoes_academicas=ops_mod.listar_operacoes(20))
        snap = visao["snapshot"]
        cal = cal_mod.resumo_calendario()
        self.txt.delete("1.0", "end")
        self.txt.insert("end", f"Semestre vigente: {cal['semestre_vigente']} | Próximo: {cal['proximo_semestre']}\n")
        self.txt.insert("end", f"Última sincronização: {snap['sincronizado_em'] or 'nunca'} ({snap['fonte'] or '—'})\n")
        self.txt.insert("end", f"Total: {len(snap['disciplinas'])} disciplina(s) · {snap['carga_horaria_total']}h ({snap['creditos_total']} créditos)\n\n")
        for d in snap["disciplinas"]:
            self.txt.insert("end", f"[{d['status'].upper()}] {d['codigo']}-{d['turma']} — {d['nome']} | {d['horario_humano'] or d['horario']} | {d['local']}\n")
        conflitos = (visao["grade_completa"] or {}).get("conflitos") or []
        if conflitos:
            self.txt.insert("end", "\n⚠️ CONFLITOS DETECTADOS:\n")
            for c in conflitos:
                self.txt.insert("end", f"  • {c['descricao']}\n")


class TelaDesempenho(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=14)
        self.app = app
        self._monitor = obter_monitor_recursos()
        topo = ttk.Frame(self)
        topo.pack(fill="x", pady=(0, 8))
        ttk.Label(topo, text="⚡ Desempenho & Benchmarks (Simulado)", font=("Segoe UI", 13, "bold")).pack(side="left")
        ttk.Button(topo, text="?", width=3, command=lambda: messagebox.showinfo("Ajuda — Desempenho", TEXTO_AJUDA_DESEMPENHO)).pack(side="right")

        acoes = ttk.Frame(self)
        acoes.pack(fill="x", pady=(0, 8))
        ttk.Button(acoes, text="↻ Atualizar recursos", command=self.recarregar).pack(side="left", padx=(0, 6))
        ttk.Button(acoes, text="▶️ Benchmark Rápido (Simulado)", command=self._rodar_bench).pack(side="left")

        self.txt = tk.Text(self, wrap="word", height=22)
        self.txt.pack(fill="both", expand=True)
        self.recarregar()

    def recarregar(self):
        m = self._monitor.amostrar()
        app_m = m["app"]
        sys_m = m["sistema"]
        arm = m["armazenamento"]
        self.txt.delete("1.0", "end")
        self.txt.insert("end", "=== MONITORAMENTO REAL DE RECURSOS ===\n")
        self.txt.insert("end", f"SIGAA Sniper (PID {m['pid']}): RAM={app_m['ram_atual_mb']} MB (pico={app_m['ram_pico_mb']} MB) | CPU={app_m['cpu_atual_pct']}% | Threads={app_m['threads']}\n")
        if sys_m.get("ram"):
            self.txt.insert("end", f"Computador: RAM={sys_m['ram']['usada_mb']}/{sys_m['ram']['total_mb']} MB ({sys_m['ram']['percentual']}%) | CPU total={sys_m['cpu_total_pct']}%\n")
        self.txt.insert("end", f"Armazenamento: histórico={arm['historico_mb']} MB | catálogo={arm['catalogo_mb']} MB | logs={arm['logs_mb']} MB\n\n")
        self.txt.insert("end", "=== HISTÓRICO DE BENCHMARKS ===\n")
        for b in bench_mod.listar_benchmarks(limite=10):
            self.txt.insert("end", f"• {b['criado_em_txt']} | {b['id']} | v{b['versao']} | {b['perfil']} | {b['status']} ({b['duracao_seg']}s)\n")

    def _rodar_bench(self):
        def _bg():
            res = bench_mod.executar_benchmark(perfil="rapido")
            self.after(0, lambda: (self.recarregar(), messagebox.showinfo("Benchmark concluído", f"{res['id']} finalizado em {res['duracao_seg']}s ({res['status']}).")))
        threading.Thread(target=_bg, daemon=True).start()
