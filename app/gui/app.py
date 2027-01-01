"""
Janela principal da GUI — seção 4 do pedido.

Navegação lateral simples (lista de botões) trocando o frame de conteúdo,
para ficar fácil de auditar (seção 51): cada tela é um arquivo em
app/gui/screens/, sem frameworks extras além de tkinter/ttk (decisão tomada
com o usuário: Tkinter + ttk puro, zero dependência de GUI extra).
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox
from typing import Callable, Optional

from app.core.config import aplicar_segredos_notificacao_salvos, carregar_disciplinas, carregar_settings, salvar_settings
from app.core.credentials import encerrar_sessao, obter_sessao
from app.core.factory import construir_motor
from app.core.diagnostics import VERSAO_APP
from app.core.runner import ExecutorMotor
from app.utils.cleanup import limpar_debug_dumps

# Fase 6 (010): o tema precisa estar definido ANTES de importar as telas — as
# cores delas (cor(...)) são lidas quando cada tela é criada/importada.
from app.gui import tema as _tema
_tema.definir_tema(str(_tema._carregar_preferencias().get("tema", "claro")))

from app.gui.screens.credenciais import TelaCredenciais  # noqa: E402
from app.gui.screens.disciplinas import TelaDisciplinas
from app.gui.screens.execucao import TelaExecucao
from app.gui.screens.notificacoes import TelaNotificacoes
from app.gui.screens.avancado import TelaAvancado
from app.gui.screens.dashboard import TelaDashboard
from app.gui.screens.logs import TelaLogs
from app.gui.screens.historico import TelaHistorico
from app.gui.screens.diagnostico import TelaDiagnostico
from app.gui.screens.experimental import TelaExperimental
from app.gui.screens.ajuda import TelaAjuda
from app.gui.screens.sobre import TelaSobre
from app.gui.screens.v7_telas import TelaCatalogo, TelaDesempenho, TelaMinhaMatricula, TelaPlanejamento
from app.gui.barra_status import BarraStatus
from app.gui.disclaimer_dialog import DialogoAvisoLegal
from app.gui.responsive import aplicar_geometria_responsiva, barras_quebram_linha, na_tela
from app.gui.tema import cor


class SniperApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"SIGAA Sniper — v{VERSAO_APP}")
        # Bug real relatado pelo usuário: um tamanho fixo (980x680) podia ser
        # maior que a tela disponível (notebooks menores, escala de DPI),
        # abrindo a janela cortada sem indicação de que dava pra rolar.
        # Agora o tamanho é calculado a partir da resolução real da tela,
        # nunca ultrapassando 90% dela, e cada tela internamente também é
        # rolável (ver app/gui/responsive.py) como segunda camada de segurança.
        barras_quebram_linha(self)
        escala = max(1.0, _tema.preparar(self)["escala_fonte"] / 100)  # tema claro/escuro e escala de fonte (Fase 6, 010)
        aplicar_geometria_responsiva(self, largura_ideal=int(1080 * escala), altura_ideal=740, largura_min=int(760 * escala), altura_min=560)
        self.aceitou_aviso_legal = True

        # Aviso legal obrigatório em TODA execução (seção 94.8) — mostrado
        # como um modal (grab_set) por cima da janela principal, e "aceitar
        # antes" não é lembrado entre execuções (nada aqui é salvo em disco).
        #
        # BUG REAL CORRIGIDO: a versão anterior escondia a janela principal
        # com self.withdraw() ANTES de criar o diálogo transient(self). No
        # Windows, uma janela transient de um "owner" escondido também fica
        # travada em estado "withdrawn" e nunca é exibida de verdade — o
        # programa ficava esperando para sempre um clique numa janela
        # invisível (terminal "travado", GUI nunca abria). Confirmado com
        # `winfo_viewable()`/`state()` antes e depois da correção: a janela
        # simplesmente nunca era mapeada na tela. A correção é manter a
        # janela principal visível (nunca escondida) antes de abrir o
        # diálogo transient — o grab_set() já impede qualquer interação com
        # ela enquanto o aviso não for respondido, então não há problema em
        # deixá-la visível (em branco) por trás do aviso.
        self.update_idletasks()
        dlg = DialogoAvisoLegal(self)
        self.wait_window(dlg)
        from app.core import auditoria
        auditoria.definir_origem("interface grafica")
        if not dlg.aceito:
            auditoria.registrar("aviso_recusado")
            self.aceitou_aviso_legal = False
            self.destroy()
            return
        auditoria.registrar_aceite_aviso()

        self.sessao = obter_sessao()
        self.settings = carregar_settings()
        self.disciplinas = carregar_disciplinas()

        aplicar_segredos_notificacao_salvos(self.sessao.notificacao)

        self._executor: Optional[ExecutorMotor] = None
        self._execucao_info: dict = {}
        self._motor = None
        self._parando = False

        limpar_debug_dumps(manter=self.settings["logs"]["arquivos_mantidos"])  # limpeza automática silenciosa ao abrir (seção 28)
        try:
            from app.core.operacoes_academicas import reconciliar_apos_reinicio
            reconciliar_apos_reinicio()
        except Exception:
            pass

        self._construir_layout()
        self.protocol("WM_DELETE_WINDOW", self._ao_fechar)
        self._checar_encerramento_anterior()
        from app.core.distribuicao import verificar_ao_abrir
        verificar_ao_abrir(self.settings, lambda r: na_tela(self, lambda: self.lbl_versao_nova.config(
            text=f"🔄 Há uma versão nova: {r['ultima']}")))
        self._talvez_mostrar_assistente_primeira_execucao()

    def _talvez_mostrar_assistente_primeira_execucao(self):
        """Seção 74 — só na primeira vez (nenhuma configuração salva ainda)."""
        from app.gui.wizard_primeira_execucao import AssistentePrimeiraExecucao
        from app.core.configuracao_inicial import primeira_execucao
        if primeira_execucao(self.settings, self.disciplinas):
            AssistentePrimeiraExecucao(self, self)

    def _construir_layout(self):
        container = ttk.Frame(self)
        container.pack(fill="both", expand=True)

        sidebar = ttk.Frame(container, width=190, padding=10)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        ttk.Label(sidebar, text="SIGAA Sniper", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        ttk.Label(sidebar, text=f"Versão {VERSAO_APP}", foreground=cor("#666"), font=("Segoe UI", 8)).pack(anchor="w")
        self.lbl_versao_nova = ttk.Label(sidebar, text="", foreground=cor("#0969da"), font=("Segoe UI", 8), cursor="hand2", wraplength=165)
        self.lbl_versao_nova.pack(anchor="w", pady=(0, 12))
        self.lbl_versao_nova.bind("<Button-1>", lambda _e: self._mostrar("sobre"))

        direita = ttk.Frame(container)
        direita.pack(side="left", fill="both", expand=True)
        self.barra_status = BarraStatus(direita, self)
        self.barra_status.pack(side="top", fill="x")
        ttk.Separator(direita, orient="horizontal").pack(side="top", fill="x")

        self.conteudo = ttk.Frame(direita)
        self.conteudo.pack(side="top", fill="both", expand=True)

        self._telas = {}
        self._registrar_tela("execucao", "▶️ Execução", TelaExecucao)
        self._registrar_tela("dashboard", "📊 Dashboard", TelaDashboard)
        self._registrar_tela("catalogo", "🔎 Catálogo", TelaCatalogo)
        self._registrar_tela("planejamento", "🗓️ Planejamento", TelaPlanejamento)
        self._registrar_tela("minha-matricula", "🎓 Minha Matrícula", TelaMinhaMatricula)
        self._registrar_tela("logs", "📜 Logs", TelaLogs)
        self._registrar_tela("historico", "🗂️ Histórico", TelaHistorico)
        self._registrar_tela("desempenho", "⚡ Desempenho", TelaDesempenho)
        self._registrar_tela("credenciais", "🔑 Credenciais", TelaCredenciais)
        self._registrar_tela("disciplinas", "📚 Disciplinas", TelaDisciplinas)
        self._registrar_tela("notificacoes", "🔔 Notificações", TelaNotificacoes)
        self._registrar_tela("avancado", "⚙️ Config. Avançadas", TelaAvancado)
        self._registrar_tela("diagnostico", "🩺 Diagnóstico", TelaDiagnostico)
        self._registrar_tela("experimental", "🧪 Experimental", TelaExperimental)
        self._registrar_tela("ajuda", "❓ Ajuda", TelaAjuda)
        self._registrar_tela("sobre", "ℹ️ Sobre", TelaSobre)

        for nome, rotulo, _cls in self._ordem_menu:
            ttk.Button(sidebar, text=rotulo, command=lambda n=nome: self._mostrar(n)).pack(fill="x", pady=2)

        self._mostrar("execucao")

    def report_callback_exception(self, tipo, erro, _rastro):
        """Um botão com erro avisa quem clicou, em vez de não fazer nada."""
        messagebox.showerror("Algo deu errado", f"{tipo.__name__}: {erro}\n\nO programa continua aberto. Se repetir, gere o "
                             "pacote de suporte em Diagnóstico.")

    def _registrar_tela(self, nome, rotulo, classe):
        if not hasattr(self, "_ordem_menu"):
            self._ordem_menu = []
        self._ordem_menu.append((nome, rotulo, classe))
        frame = classe(self.conteudo, self)
        frame.place(relx=0, rely=0, relwidth=1, relheight=1)
        self._telas[nome] = frame

    def _mostrar(self, nome):
        if nome == "desempenho":
            self._telas[nome].recarregar()  # mede ao abrir: os números da inicialização já não valem
        self._telas[nome].tkraise()

    def recarregar_telas(self):
        """Atualiza os campos das telas a partir de self.settings/self.disciplinas/
        self.sessao. As telas são construídas uma única vez; sem isto, depois do
        assistente de primeira execução, de "Restaurar padrões" ou de "Importar",
        elas continuavam mostrando os valores antigos (bug real: na aba
        Disciplinas a lista ficava desatualizada e "Remover"/"Editar" agiam sobre
        outra disciplina; na aba Avançado, "Salvar" regravava os valores antigos
        por cima dos restaurados)."""
        for tela in self._telas.values():
            recarregar = getattr(tela, "recarregar", None)
            if recarregar:
                try:
                    recarregar()
                except Exception:
                    pass  # atualizar a tela nunca pode derrubar a GUI

    def _checar_encerramento_anterior(self):
        """Seção 54: avisa se a execução anterior do motor não terminou de forma
        controlada — sem nunca assumir que uma matrícula foi confirmada por causa disso."""
        from app.core.crash_recovery import verificar_encerramento_anterior
        marcador = verificar_encerramento_anterior()
        if marcador:
            messagebox.showwarning(
                "Execução anterior não finalizada normalmente",
                f"A execução anterior do motor (iniciada em {marcador.get('inicio', '?')}, "
                f"modo: {marcador.get('modo', '?')}) não foi encerrada de forma controlada — "
                "o programa pode ter sido fechado abruptamente ou travado.\n\n"
                "Isso NÃO significa que uma matrícula foi confirmada. Se tiver dúvida, "
                "verifique manualmente no SIGAA.",
            )

    # ── Ponte com o motor assíncrono (rodando em thread separada) ──────────

    def salvar_settings(self):
        salvar_settings(self.settings)

    def iniciar_motor(self, ao_finalizar: Callable[[Optional[Exception]], None], demo: bool = False):
        if self._executor and self._executor.em_execucao():
            raise RuntimeError("O motor já está em execução. Pare antes de iniciar de novo.")
        motor = construir_motor(self.settings, self.sessao, self.disciplinas, demo=demo)
        self._motor = motor  # o Dashboard lê o estado direto do motor (Fase 2)
        self._executor = ExecutorMotor(motor, ao_finalizar=ao_finalizar)
        self._execucao_info = {"modo": self.settings["modo"], "dry_run": True if demo else self.settings["dry_run"], "demo": demo}
        self._parando = False
        self._executor.iniciar()
        self.barra_status.atualizar_agora()

    def parar_motor(self):
        if self._executor:
            self._parando = bool(self._executor.em_execucao())
            self._executor.parar()
            self.barra_status.atualizar_agora()

    def estado_execucao(self) -> dict:
        """Estado atual para a barra de status (e para quem mais precisar)."""
        rodando = bool(self._executor and self._executor.em_execucao())
        if not rodando:
            self._parando = False
            return {"em_execucao": False}
        return {"em_execucao": True, "parando": self._parando, "pausado": bool(getattr(self._motor, "pausado", False)),
                "motivo_pausa": getattr(self._motor, "motivo_pausa", None), **self._execucao_info}

    def pausar_motor(self) -> None:
        if self._executor and self._executor.em_execucao() and hasattr(self._motor, "pausar"):
            self._executor.chamar(self._motor.pausar, "usuario")

    def retomar_motor(self) -> bool:
        """False quando a pausa é da janela de execução (só ela retoma)."""
        if getattr(self._motor, "motivo_pausa", None) == "janela":
            return False
        if self._executor and self._executor.em_execucao() and hasattr(self._motor, "retomar"):
            self._executor.chamar(self._motor.retomar, "usuario")
        return True

    def aplicar_disciplinas_na_execucao(self, adicionar=(), remover=()) -> bool:
        """Sugestão 037: mudanças de disciplina valem na hora para a execução em andamento."""
        if not (self._executor and self._executor.em_execucao() and hasattr(self._motor, "adicionar_alvo")):
            return False
        for chave in remover:
            self._executor.chamar(self._motor.remover_alvo, chave)
        for d in adicionar:
            if d.ativa:
                self._executor.chamar(self._motor.adicionar_alvo, d.como_alvo())
        return True

    def _ao_fechar(self):
        if self._executor and self._executor.em_execucao():
            if not messagebox.askyesno("Sair", "O monitor ainda está em execução. Parar e sair mesmo assim?"):
                return
            self._executor.parar()
            self._executor.aguardar(timeout=5)
        for tela in self._telas.values():
            if hasattr(tela, "encerrar_tarefas"):
                try:
                    tela.encerrar_tarefas()
                except Exception:
                    pass
        encerrar_sessao()  # apaga credenciais da memória antes de fechar
        self.destroy()


def main():
    app = SniperApp()
    if not app.aceitou_aviso_legal:
        return  # usuário recusou o aviso legal — a janela já foi destruída, não há o que rodar
    app.mainloop()


if __name__ == "__main__":
    main()
