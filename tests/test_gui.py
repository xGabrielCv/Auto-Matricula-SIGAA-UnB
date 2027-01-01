"""GUI (Tkinter): aviso legal, construção das telas e as correções de sincronização."""
from __future__ import annotations

import pytest

tk = pytest.importorskip("tkinter")


def _tk_disponivel() -> bool:
    try:
        r = tk.Tk()
        r.destroy()
        return True
    except tk.TclError:
        return False


pytestmark = pytest.mark.skipif(not _tk_disponivel(), reason="sem ambiente gráfico para o Tkinter")


def test_aviso_legal_so_libera_com_as_5_confirmacoes():
    from app.gui.disclaimer_dialog import DialogoAvisoLegal
    raiz = tk.Tk()
    try:
        dlg = DialogoAvisoLegal(raiz)
        assert len(dlg.vars_confirmacao) == 5
        assert str(dlg.btn_continuar.cget("state")) == "disabled"
        variaveis = list(dlg.vars_confirmacao.values())
        for v in variaveis[:-1]:
            v.set(True)
        dlg._atualizar_botao()
        assert str(dlg.btn_continuar.cget("state")) == "disabled"
        variaveis[-1].set(True)
        dlg._atualizar_botao()
        assert str(dlg.btn_continuar.cget("state")) == "normal"
        dlg._aceitar()
        assert dlg.aceito is True
    finally:
        raiz.destroy()


@pytest.fixture
def app_gui(monkeypatch):
    import app.gui.app as modulo

    class AvisoAceito:
        aceito = True

        def __init__(self, _parent):
            pass

    monkeypatch.setattr(modulo, "DialogoAvisoLegal", AvisoAceito)
    monkeypatch.setattr(modulo.SniperApp, "wait_window", lambda self, w=None: None)
    monkeypatch.setattr(modulo.SniperApp, "_talvez_mostrar_assistente_primeira_execucao", lambda self: None)
    erros = []
    monkeypatch.setattr(modulo.SniperApp, "report_callback_exception", lambda self, tipo, erro, rastro: erros.append(f"{tipo.__name__}: {erro}"))
    janela = modulo.SniperApp()
    janela.withdraw()
    yield janela
    janela.destroy()
    assert not erros, "nenhum clique nem ajuste de tela pode terminar em erro"


def test_primeira_abertura_com_o_aviso_legal_de_verdade(monkeypatch, raiz_temporaria):
    """Regressão da 8.2.0: a margem do rodapé do aviso abria um "Algo deu errado" logo na entrada."""
    import app.gui.app as modulo
    erros, tamanhos = [], []
    monkeypatch.setattr(modulo.SniperApp, "report_callback_exception", lambda self, tipo, erro, rastro: erros.append(f"{tipo.__name__}: {erro}"))
    monkeypatch.setattr(modulo.SniperApp, "_talvez_mostrar_assistente_primeira_execucao", lambda self: None)

    def responder(app, aviso):
        for largura in (680, 520, 900):
            aviso.geometry(f"{largura}x560")
            _assentar(aviso)
            tamanhos.append(aviso.winfo_width())
        for v in aviso.vars_confirmacao.values():
            v.set(True)
        aviso._aceitar()

    monkeypatch.setattr(modulo.SniperApp, "wait_window", responder)
    janela = modulo.SniperApp()
    try:
        _assentar(janela)
        assert janela.aceitou_aviso_legal and len(set(tamanhos)) == 3
    finally:
        janela.destroy()
    assert not erros


def test_todas_as_telas_constroem(app_gui):
    esperadas = {"execucao", "dashboard", "catalogo", "planejamento", "minha-matricula", "logs", "historico",
                 "desempenho", "credenciais", "disciplinas", "notificacoes", "avancado", "diagnostico",
                 "experimental", "ajuda", "sobre"}
    assert set(app_gui._telas) == esperadas
    for nome in esperadas:
        app_gui._mostrar(nome)
        app_gui.update_idletasks()


def test_recarregar_telas_apos_restaurar(app_gui):
    from app.core.config import Disciplina, restaurar_padroes
    tela_av = app_gui._telas["avancado"]
    tela_av.var_workers.set(3)
    app_gui.settings["num_workers"] = 3
    app_gui.settings = restaurar_padroes(app_gui.settings)
    app_gui.disciplinas.append(Disciplina("FGA0211", "01", 673))
    app_gui.sessao.sigaa.usuario = "200012345"
    app_gui.recarregar_telas()
    assert tela_av.var_workers.get() == 8
    assert app_gui._telas["disciplinas"].tree.get_children() == ("0",)
    assert app_gui._telas["credenciais"].var_usuario.get() == "200012345"


def test_editar_disciplina_nao_reativa(app_gui, monkeypatch):
    from app.core.config import Disciplina
    import app.gui.screens.disciplinas as tela_mod

    app_gui.disciplinas.append(Disciplina("FGA0211", "01", 673, ativa=False))
    tela = app_gui._telas["disciplinas"]
    tela.recarregar()
    tela.tree.selection_set("0")

    class DialogoFalso:
        def __init__(self, _parent, _d=None):
            self.resultado = Disciplina("FGA0211", "02", 673)  # ativa=True por padrão, como o diálogo real

    monkeypatch.setattr(tela_mod, "DialogoDisciplina", DialogoFalso)
    monkeypatch.setattr(tela, "wait_window", lambda _w: None)
    tela._editar()
    assert app_gui.disciplinas[0].turma == "02"
    assert app_gui.disciplinas[0].ativa is False


# ── Fase 1 ───────────────────────────────────────────────────────────────

def test_barra_de_status_reflete_modo_e_matricula_real(app_gui):
    from app.gui.barra_status import descrever_estado
    assert descrever_estado({"em_execucao": False})[1] == "parado"
    assert descrever_estado({"em_execucao": True, "modo": "monitoramento"})[1] == "monitoramento"
    assert descrever_estado({"em_execucao": True, "modo": "matricula", "dry_run": True})[1] == "dry_run"
    texto, chave = descrever_estado({"em_execucao": True, "modo": "matricula", "dry_run": False})
    assert chave == "real" and "REAL" in texto
    assert descrever_estado({"em_execucao": True, "parando": True, "modo": "matricula"})[1] == "parando"

    class ExecutorFalso:
        def em_execucao(self):
            return True

    app_gui._executor = ExecutorFalso()
    app_gui._execucao_info = {"modo": "matricula", "dry_run": False}
    app_gui.barra_status.atualizar_agora()
    assert "MATRÍCULA REAL" in app_gui.barra_status.lbl_estado.cget("text")
    assert "req/s" in app_gui.barra_status.lbl_carga.cget("text")
    app_gui._executor = None
    app_gui.barra_status.atualizar_agora()
    assert "Parado" in app_gui.barra_status.lbl_estado.cget("text")


def test_preset_de_carga_na_tela_avancada(app_gui):
    tela = app_gui._telas["avancado"]
    assert tela.var_preset.get() == "Moderado (recomendado)"
    tela.var_preset.set("Leve")
    tela._aplicar_preset()
    assert tela.var_workers.get() == 4 and tela.var_intervalo.get() == 1.5
    assert "(baixa)" in tela.lbl_carga.cget("text")
    tela.var_workers.set(7)
    assert tela.var_preset.get() == "Personalizado"


def test_credenciais_invalidas_na_gui(app_gui, monkeypatch):
    import app.gui.screens.credenciais as tela_mod
    avisos = []
    monkeypatch.setattr(tela_mod.messagebox, "showwarning", lambda titulo, texto: avisos.append(texto))
    tela = app_gui._telas["credenciais"]
    tela.var_usuario.set("200012345"); tela.var_senha.set("x"); tela.var_cpf.set("12345678900"); tela.var_nascimento.set("01022003")
    tela._salvar()
    assert avisos and "CPF inválido" in avisos[0]
    assert tela.var_nascimento.get() == "01/02/2003"
    tela.var_cpf.set("12345678909")
    tela._salvar()
    assert len(avisos) == 1 and "memória" in tela.lbl_status.cget("text")


def test_dialogo_de_lote_previa_e_adiciona(app_gui, monkeypatch):
    from app.core.config import Disciplina
    import app.gui.screens.disciplinas as tela_mod
    monkeypatch.setattr(tela_mod.messagebox, "askyesno", lambda *a, **k: True)
    tela = app_gui._telas["disciplinas"]
    dlg = tela_mod.DialogoLote(tela, [Disciplina("FGA0211", "01", 673)])
    dlg.txt.insert("1.0", "FGA0211 01 673\nMAT0025 02 518\nCIC0004 03 99999\nruim")
    dlg._previsualizar()
    assert len(dlg.tree.get_children()) == 4
    assert str(dlg.btn_adicionar.cget("state")) == "normal" and "2" in dlg.btn_adicionar.cget("text")
    dlg._adicionar()
    assert [d.chave() for d in dlg.resultado] == ["MAT0025-02", "CIC0004-03"]


# ── Fase 2 ───────────────────────────────────────────────────────────────

def test_dashboard_da_gui_mostra_dados_do_motor(app_gui, monkeypatch):
    import httpx
    from app.core import engine
    from tests.test_engine_fluxo import SigaaSimulado, montar, rodar_ate
    simulado = SigaaSimulado(vagas=0)
    simulado.falhar_busca_a_cada = 2  # metade das buscas devolve HTTP 500 (sessão expirada)
    original = httpx.AsyncClient
    monkeypatch.setattr(engine.httpx, "AsyncClient", lambda *a, **k: original(*a, **{**k, "transport": httpx.MockTransport(simulado)}))
    motor, _ = montar(dry_run=True)
    rodar_ate(motor, lambda m: m.telemetria.erros["sessao"] >= 2)

    tela = app_gui._telas["dashboard"]
    tela._atualizar()  # antes de qualquer execução: sem dados do motor
    assert tela.tree_alvos.get_children() == ()
    app_gui._motor = motor
    tela._atualizar()
    linha = tela.tree_alvos.item(tela.tree_alvos.get_children()[0], "values")
    assert linha[0] == "FGA0211-01" and linha[1] == "Sem vagas" and int(linha[4]) >= 1
    assert tela.tree_erros.exists("sessao")
    tela.tree_erros.selection_set("sessao")
    tela._mostrar_acao_erro()
    assert "O que fazer" in tela.lbl_acao_erro.cget("text")
    assert tela.tree.get_children() == ("W0",) and "Encerrado" in tela.tree.item("W0", "values")[3]
    assert tela.lbl_fase.cget("text") == "Execução encerrada."
    app_gui._mostrar("dashboard")
    app_gui.update_idletasks()
    tela._atualizar()
    assert tela.btn_resumo.winfo_ismapped()


# ── Fase 3 ───────────────────────────────────────────────────────────────

def test_tela_historico_da_gui(app_gui, monkeypatch, tmp_path):
    from datetime import datetime
    import app.gui.screens.historico as tela_mod
    from app.core import historico
    from tests.test_historico import _resumo
    agora = datetime.now().replace(microsecond=0)
    historico.registrar_execucao(_resumo("g1", agora, vagas=2))
    historico.registrar_execucao(_resumo("g2", agora, alvos=("MAT0025-02",)))
    tela = app_gui._telas["historico"]
    tela.recarregar()
    assert set(tela.tree.get_children()) == {"g1", "g2"} and "2 execução" in tela.lbl_totais.cget("text")
    tela.var_disciplina.set("MAT0025-02")
    tela.recarregar()
    assert tela.tree.get_children() == ("g2",)
    tela.tree.selection_set("g2")
    tela._mostrar_detalhe()
    assert "Resumo da execução g2" in tela.txt.get("1.0", "end")
    destino = tmp_path / "h.csv"
    monkeypatch.setattr(tela_mod.filedialog, "asksaveasfilename", lambda **k: str(destino))
    monkeypatch.setattr(tela_mod.messagebox, "showinfo", lambda *a, **k: None)
    tela._exportar()
    assert "g2" in destino.read_text(encoding="utf-8-sig") and "g1" not in destino.read_text(encoding="utf-8-sig")
    monkeypatch.setattr(tela_mod.messagebox, "askyesno", lambda *a, **k: True)
    tela._apagar()
    tela.recarregar()
    assert tela.tree.get_children() == ()


def test_historico_nas_configuracoes_avancadas_da_gui(app_gui):
    tela = app_gui._telas["avancado"]
    assert tela.var_hist_ativo.get() is True and tela.var_hist_dias.get() == 180
    tela.var_hist_ativo.set(False)
    tela.var_hist_dias.set(30)
    assert tela._coletar_settings_da_tela()["historico"] == {"ativo": False, "dias_retencao": 30}


# ── Fase 4 ───────────────────────────────────────────────────────────────

def test_execucao_pausa_e_disciplinas_ao_vivo_na_gui(app_gui, monkeypatch):
    import app.gui.screens.disciplinas as tela_mod
    from app.core.config import Disciplina
    chamadas = []

    class MotorFalso:
        pausado = False
        motivo_pausa = None

        def pausar(self, motivo):
            self.pausado, self.motivo_pausa = True, motivo

        def retomar(self, motivo):
            self.pausado, self.motivo_pausa = False, None

        def adicionar_alvo(self, item):
            chamadas.append(("add", tuple(item)))

        def remover_alvo(self, chave):
            chamadas.append(("rem", chave))

    class ExecutorFalso:
        def em_execucao(self):
            return True

        def chamar(self, f, *a):
            f(*a)

    app_gui._motor, app_gui._executor = MotorFalso(), ExecutorFalso()
    tela = app_gui._telas["execucao"]
    tela._alternar_pausa()
    assert app_gui._motor.pausado and app_gui.estado_execucao()["pausado"] and tela.btn_pausar.cget("text") == "▶️ Retomar"
    app_gui.barra_status.atualizar_agora()
    assert "Pausado" in app_gui.barra_status.lbl_estado.cget("text")
    tela._alternar_pausa()
    assert not app_gui._motor.pausado
    app_gui._motor.pausado, app_gui._motor.motivo_pausa = True, "janela"
    assert app_gui.retomar_motor() is False  # só a janela retoma

    disc = app_gui._telas["disciplinas"]

    class DialogoFalso:
        def __init__(self, _parent, _d=None):
            self.resultado = Disciplina("FGA0211", "02", 673, grupo="calculo", prioridade="alta")

    monkeypatch.setattr(tela_mod, "DialogoDisciplina", DialogoFalso)
    monkeypatch.setattr(disc, "wait_window", lambda _w: None)
    disc._adicionar()
    assert ("add", ("FGA0211", "02", 673, "calculo", "alta")) in chamadas
    assert "execução em andamento" in disc.lbl_aplicado.cget("text")
    assert disc.tree.item("0", "values")[4] == "calculo"
    disc.tree.selection_set("0")
    disc._alternar_ativa()
    assert ("rem", "FGA0211-02") in chamadas
    app_gui._executor = None


# ── Fase 5 ───────────────────────────────────────────────────────────────

def test_observabilidade_na_gui(app_gui, monkeypatch, tmp_path, raiz_temporaria):
    import io
    import time
    import zipfile

    import httpx
    import app.gui.screens.diagnostico as diag_mod
    from app.core import engine
    from tests.test_engine_fluxo import SigaaSimulado, montar, rodar_ate

    # Dashboard: última tentativa com as etapas.
    simulado = SigaaSimulado(vagas=2)
    original = httpx.AsyncClient
    monkeypatch.setattr(engine.httpx, "AsyncClient", lambda *a, **k: original(*a, **{**k, "transport": httpx.MockTransport(simulado)}))
    motor, _ = montar(dry_run=True)
    rodar_ate(motor, lambda m: not m.alvos_ativos)
    app_gui._motor = motor
    dash = app_gui._telas["dashboard"]
    dash._atualizar()
    assert "sucesso (DRY RUN)" in dash.lbl_tentativa.cget("text") and "turma selecionada" in dash.lbl_tentativa.cget("text")

    # Diagnóstico: completo com segurança, recomendações, páginas e pacote de suporte.
    tela = app_gui._telas["diagnostico"]
    app_gui.settings.update(num_workers=20, intervalo_busca=0.3)
    app_gui.salvar_settings()
    tela._rodar_thread()
    app_gui.update()
    assert "Segurança: Carga alta" in tela.txt.get("1.0", "end")
    tela._recomendacoes()
    assert "Nenhuma recomendação agora" in tela.txt.get("1.0", "end")
    tela._paginas()
    assert "Nenhuma página capturada" in tela.txt.get("1.0", "end")
    (raiz_temporaria / "logs").mkdir(exist_ok=True)
    (raiz_temporaria / "logs" / f"debug_W0_selecao_falha_FGA0211_{int(time.time())}.html").write_text(
        "<div id='info-usuario'>JOAO</div><p>Turma lotada</p>", encoding="utf-8")
    destino = tmp_path / "suporte.zip"
    monkeypatch.setattr(diag_mod.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(diag_mod.filedialog, "asksaveasfilename", lambda **k: str(destino))
    tela._pacote()
    nomes = zipfile.ZipFile(io.BytesIO(destino.read_bytes())).namelist()
    assert "LEIA-ME.txt" in nomes and any(n.startswith("paginas/") for n in nomes)
    assert "Pacote de suporte salvo" in tela.txt.get("1.0", "end")

    # Configurações avançadas: alertas por limiar entram nas configurações salvas.
    av = app_gui._telas["avancado"]
    av.var_alerta_taxa.set(45)
    assert av._coletar_settings_da_tela()["alertas"]["taxa_erro_pct"] == 45


# ── Fase 6 ───────────────────────────────────────────────────────────────

def test_perfis_versoes_e_acoes_na_gui(app_gui, monkeypatch):
    import app.gui.screens.avancado as av_mod
    from tkinter import simpledialog
    av = app_gui._telas["avancado"]
    monkeypatch.setattr(simpledialog, "askstring", lambda *a, **k: "Calmo")
    monkeypatch.setattr(av_mod.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(av_mod.messagebox, "showinfo", lambda *a, **k: None)
    av._salvar_perfil()
    assert av.var_perfil.get() == "Calmo" and list(av.combo_perfis["values"]) == ["Calmo"]
    app_gui.settings["num_workers"] = 3
    app_gui.salvar_settings()
    av._aplicar_perfil()
    assert app_gui.settings["num_workers"] == 8 and av.var_workers.get() == 8  # telas recarregadas
    janela = av._versoes()
    arvore = [w for w in janela.winfo_children() if w.winfo_class() == "Treeview"][0]
    assert arvore.get_children()
    janela.destroy()
    av._apagar_perfil()
    assert list(av.combo_perfis["values"]) == []
    arvore = app_gui._telas["historico"]._acoes()
    acoes = [arvore.item(i, "values")[1] for i in arvore.get_children()]
    assert "Aplicou um perfil" in acoes and "Salvou um perfil" in acoes
    arvore.winfo_toplevel().destroy()
    assert "Lista embutida" in app_gui._telas["disciplinas"].lbl_deptos.cget("text")


def test_novos_canais_de_notificacao_na_gui(app_gui):
    tela = app_gui._telas["notificacoes"]
    tela.var_webhook_ativo.set(True)
    tela.var_webhook_url.set("http://inseguro")
    tela._salvar_config()
    assert "https" in tela.lbl_status.cget("text") and app_gui.sessao.notificacao.webhook_url == ""
    tela.var_webhook_url.set("https://discord.com/api/webhooks/1/x")
    tela.var_email_ativo.set(True)
    tela.vars_email["servidor"].set("smtp.exemplo.com")
    tela._salvar_config()  # e-mail ativo sem usuário/destinatário: recusado antes de mexer na configuração
    assert "e-mail" in tela.lbl_status.cget("text") and not app_gui.settings["notificacoes"]["email_ativo"]
    tela.vars_email["usuario"].set("eu@exemplo.com")
    tela.vars_email["destinatario"].set("eu@exemplo.com")
    tela.var_email_seguranca.set("ssl")
    tela.var_email_senha.set("pw")
    tela._salvar_config()
    cfg = app_gui.settings["notificacoes"]
    assert cfg["webhook_ativo"] and cfg["email"]["servidor"] == "smtp.exemplo.com" and cfg["email"]["seguranca"] == "ssl"
    assert app_gui.sessao.notificacao.webhook_url.startswith("https://") and app_gui.sessao.notificacao.email_senha == "pw"


# ── Pós-6.0.0 ────────────────────────────────────────────────────────────

def test_assistente_inicial_da_gui(app_gui, monkeypatch, raiz_temporaria):
    import app.gui.wizard_primeira_execucao as wiz
    from app.core.config import carregar_settings
    monkeypatch.setattr(wiz.messagebox, "showinfo", lambda *a, **k: None)
    w = wiz.AssistentePrimeiraExecucao(app_gui, app_gui)
    w._proximo()                                   # boas-vindas → credenciais
    w.dados["credenciais"].update({"usuario": "200012345", "senha": "s", "cpf": "123", "nascimento": "01/02/2003"})
    w._proximo()
    assert w.etapa == 1 and "11 dígitos" in w.lbl_erros.cget("text")   # não avança com CPF inválido
    w.dados["credenciais"]["cpf"] = "12345678909"
    w._proximo()
    assert w.etapa == 2
    w.dados["disciplinas"].append({"codigo": "FGA0211", "turma": "01", "departamento": "673", "grupo": "", "prioridade": "normal"})
    w._proximo(); w._proximo()                      # execução (padrões válidos)
    w.dados["notificacoes"].update({"webhook_ativo": True, "webhook_url": "http://inseguro"})
    w._proximo()
    assert w.etapa == 4 and "https://" in w.lbl_erros.cget("text")
    w.dados["notificacoes"]["webhook_ativo"] = False
    w._proximo(); w._voltar(); w._proximo(); w._proximo()   # voltar funciona
    assert w.etapa == 6
    w._proximo()                                   # concluir
    s = carregar_settings()
    assert s["assistente_concluido"] and app_gui.disciplinas[0].chave() == "FGA0211-01" and app_gui.sessao.sigaa.cpf == "123.456.789-09"


def test_seletor_de_departamentos_da_gui(app_gui):
    from app.gui.escolher_departamento import EscolherDepartamento
    j = EscolherDepartamento(app_gui)
    assert j.lista.size() > 100
    j.var_busca.set("gama")
    assert j.lista.size() >= 1 and "673" in j.lista.get(0)
    j.lista.selection_set(0)
    j._escolher()
    assert j.resultado[0] == 673


def test_guia_formatado_e_desempenho_sem_none(app_gui):
    from app.gui.screens.ajuda import inserir_markdown
    t = tk.Text(app_gui)
    inserir_markdown(t, ["## Título\n", "- **Vaga:** use `01` em [guia](x.md)\n", "```\n", "a **b**\n", "```\n", "|A|B|\n", "|---|---|\n", "5 * 3 * 2\n"])
    assert t.get("1.0", "end").strip() == "Título\n•  Vaga: use 01 em guia\na **b**\nA  ·  B\n5 * 3 * 2"
    assert t.tag_ranges("negrito") and t.tag_ranges("codigo") and t.tag_ranges("bloco")
    app_gui._mostrar("desempenho")
    texto = app_gui._telas["desempenho"].txt.get("1.0", "end")
    assert "CPU atual" in texto and "None" not in texto


def test_execucao_recolhe_o_que_nem_todo_mundo_usa(app_gui):
    tela = app_gui._telas["execucao"]
    tela._mostrar_mais(False)
    app_gui.settings["limite_matriculas"] = 0
    tela.recarregar()
    assert not tela.mais.winfo_manager()
    app_gui.settings["limite_matriculas"] = 1  # opção em uso nunca fica escondida
    tela.recarregar()
    assert tela.mais.winfo_manager() == "pack"


def test_opcoes_e_funcoes_iguais_as_da_web(app_gui, monkeypatch):
    import tkinter as tk
    from tkinter import messagebox, ttk
    from tests.test_v8_interfaces import _semear_historico
    for nome in ("showinfo", "showwarning", "askyesno"):
        monkeypatch.setattr(messagebox, nome, lambda *a, **k: True)

    def janela_aberta():
        return [w for tela in app_gui._telas.values() for w in tela.winfo_children() if isinstance(w, tk.Toplevel)][-1]

    def botao(janela, texto):
        fila = [janela]
        while fila:
            w = fila.pop()
            if isinstance(w, ttk.Button) and texto in w.cget("text"):
                return w
            fila += w.winfo_children()
        raise AssertionError(texto)

    av = app_gui._telas["avancado"]
    av.opcoes_web.vars["web.porta"].set("9001")
    av.opcoes_web.vars["atualizacoes.verificar_ao_abrir"].set(True)
    av._salvar()
    assert app_gui.settings["web"]["porta"] == 9001 and app_gui.settings["atualizacoes"]["verificar_ao_abrir"] is True
    av.opcoes_web.vars["web.host"].set("  ")
    av._salvar()
    assert app_gui.settings["web"]["host"] == "127.0.0.1"

    _semear_historico()
    hist = app_gui._telas["historico"]
    hist.recarregar()
    hist.tree.selection_set("a", "b")
    hist._comparar()
    assert "Buscas por segundo" in hist.txt.get("1.0", "end")
    hist._horarios()
    botao(janela_aberta(), "Usar este horário").invoke()
    assert app_gui.settings["janela"]["ativa"] is True

    plano = app_gui._telas["planejamento"]
    plano._preferencias()
    entrada = [w for w in janela_aberta().winfo_children() if isinstance(w, ttk.Entry)][1]
    entrada.insert(0, "Fulano, Beltrano")
    botao(janela_aberta(), "Usar neste plano").invoke()
    assert plano._coletar()["preferencias"]["professores_evitados"] == ["Fulano", "Beltrano"]


def test_motivo_da_falha_de_rede_aparece_na_janela(app_gui, monkeypatch):
    import time
    from tkinter import messagebox
    from app.core import calendario
    erros = []
    monkeypatch.setattr(messagebox, "showerror", lambda _t, texto, **k: erros.append(texto))

    def falhar(*a, **k):
        raise OSError("sem conexão com a SAA")
    monkeypatch.setattr(calendario, "atualizar_calendario_saa", falhar)
    app_gui._telas["minha-matricula"]._cal_saa()
    fim = time.time() + 5

    def conferir():
        app_gui.quit() if erros or time.time() > fim else app_gui.after(20, conferir)
    conferir()
    app_gui.mainloop()  # só no laço real as respostas das threads chegam à tela
    assert erros == ["sem conexão com a SAA"]


def test_graficos_e_assistente_refeito_na_gui(app_gui, monkeypatch, raiz_temporaria):
    import app.gui.wizard_primeira_execucao as wiz
    from app.core.config import carregar_settings
    from tests.test_v8_interfaces import _com_canais_ativos, _igual_ao_de_antes, _semear_historico
    monkeypatch.setattr(wiz.messagebox, "showinfo", lambda *a, **k: None)
    _semear_historico()
    for _ in range(2):  # com dados e, depois, com o período vazio
        janela = app_gui._telas["historico"]._graficos()
        janela.update()
        telas = [w for w in _descendentes(janela) if w.winfo_class() == "Canvas" and w.cget("height") in ("130", "166")]
        assert len(telas) == 3 and all(t.find_all() for t in telas)
        janela.destroy()
        from app.core import historico
        historico.apagar_tudo()
    antes = _com_canais_ativos()
    app_gui.settings = carregar_settings()
    w = wiz.AssistentePrimeiraExecucao(app_gui, app_gui)
    for _ in range(7):
        w._proximo()
    _igual_ao_de_antes(antes)


def _descendentes(w):
    for filho in w.winfo_children():
        yield filho
        yield from _descendentes(filho)


def _assentar(janela):
    import time
    for _ in range(3):
        janela.update()
        time.sleep(0.05)
    janela.update()


def test_nada_some_nem_e_cortado_na_janela_estreita(app_gui):
    """Regressão: na largura mínima, botões inteiros ("Enviar teste", "Exportar CSV"...) sumiam da tela."""
    import threading
    from tkinter import ttk
    # Um ajuste que realimenta o outro trava o update() para sempre; o teste precisa falhar, não pendurar.
    vigia = threading.Timer(90, lambda: __import__("os")._exit(3))
    vigia.daemon = True
    vigia.start()
    app_gui.deiconify()
    problemas = []
    for largura in (760, 1080):
        app_gui.geometry(f"{largura}x600+10+10")
        for nome, tela in app_gui._telas.items():
            app_gui._mostrar(nome)
            _assentar(app_gui)
            abas = [(nb, i) for nb in _descendentes(tela) if isinstance(nb, ttk.Notebook) for i in range(nb.index("end"))]
            for aba in abas or [None]:
                if aba:
                    aba[0].select(aba[1])
                    _assentar(app_gui)
                for w in _descendentes(tela):
                    if w.winfo_class() not in ("TButton", "TCombobox", "TCheckbutton", "TRadiobutton", "TLabel"):
                        continue
                    if not w.winfo_viewable():
                        sumiu = w.winfo_manager() == "pack" and w.master.winfo_viewable()
                        problemas += [(largura, nome, "sumiu", str(w.cget("text"))[:40])] if sumiu and "text" in w.keys() else []
                        continue
                    limite = min(w.master.winfo_rootx() + w.master.winfo_width(), tela.winfo_rootx() + tela.winfo_width())
                    if w.winfo_width() < w.winfo_reqwidth() - 1 or w.winfo_rootx() + w.winfo_width() > limite + 1:
                        problemas.append((largura, nome, "cortado", str(w.cget("text"))[:40] if "text" in w.keys() else w.winfo_class()))
    vigia.cancel()
    assert not problemas


def test_barra_volta_a_uma_linha_quando_alarga(app_gui):
    app_gui.deiconify()
    app_gui._mostrar("historico")
    for largura, linhas in ((760, 2), (1500, 1), (760, 2)):
        app_gui.geometry(f"{largura}x600+10+10")
        _assentar(app_gui)
        botoes = [w for w in _descendentes(app_gui._telas["historico"]) if w.winfo_class() == "TButton" and
                  ("Gráficos" in w.cget("text") or "Ações" in w.cget("text"))]
        assert len({b.winfo_rooty() for b in botoes}) == linhas


def test_graficos_ao_vivo_na_gui(app_gui):
    """Os gráficos do Dashboard abrem sem execução, recebem dados novos e param ao fechar."""
    import time
    agora = time.time()
    dados = {"snap": None}

    class Motor:
        def snapshot(self):
            return dados["snap"]
    app_gui._motor = None
    janela = app_gui._telas["dashboard"]._ver_graficos()
    janela.update()
    assert "Ainda não há dados." in [janela.buscas.itemcget(i, "text") for i in janela.buscas.find_all() if janela.buscas.type(i) == "text"]
    dados["snap"] = {"fim": agora, "telemetria": {
        "pontos": [{"t": agora - 30 + i, "req": i % 4, "p50": None if i == 10 else 200, "p95": 300, "erros": {"rede": 1}} for i in range(30)],
        "vagas_series": {"FGA0211-01": [(agora - 20, 0), (agora - 10, 2)]},
        "histograma": {"limites_ms": [100, 250], "contagens": [1, 5, 2]}}}
    janela._obter = Motor().snapshot
    janela.after_cancel(janela._after)
    janela._atualizar()
    janela.update()
    linhas = [i for i in janela.resposta.find_all() if janela.resposta.type(i) == "line" and janela.resposta.itemcget(i, "width") == "2.0"]
    assert len(linhas) == 3  # a mediana é interrompida onde não houve medida; o p95, não
    assert janela._nomes == ["FGA0211-01"] and janela._contagens == [1, 5, 2]
    janela.vagas.event_generate("<Motion>", x=janela.vagas.winfo_width() - 10, y=40)
    janela.update()
    assert "FGA0211-01 2 vaga(s)" in janela.lbl.cget("text")
    janela.destroy()
    assert janela._after is None


def test_numero_invalido_na_gui_diz_qual_campo_corrigir(app_gui, monkeypatch):
    """Regressão: letras, vazio ou vírgula num campo numérico abriam um erro em inglês do Tk."""
    from tkinter import messagebox
    avisos = []
    monkeypatch.setattr(messagebox, "showwarning", lambda _t, texto, **_k: avisos.append(texto))
    monkeypatch.setattr(messagebox, "showinfo", lambda *_a, **_k: None)
    avancado, antes = app_gui._telas["avancado"], dict(app_gui.settings)
    for valor in ("", "abc", "2,5", "nan"):
        avancado.var_workers.set(valor)
        avancado._atualizar_carga()
        avancado._salvar()
    assert len(avisos) == 4 and all("Número de workers" in a for a in avisos)
    assert app_gui.settings == antes
    avancado.var_workers.set("4")
    avancado.var_intervalo.set("1,5")
    avancado._salvar()
    assert (app_gui.settings["num_workers"], app_gui.settings["intervalo_busca"]) == (4, 1.5)


def test_notificacoes_nao_salvas_nao_mudam_nada_na_gui(app_gui, raiz_temporaria):
    import copy
    tela, antes = app_gui._telas["notificacoes"], copy.deepcopy(app_gui.settings)
    tela.var_alarme_ativo.set(True)
    for var, valor in ((tela.var_alarme_rep, "99"), (tela.var_alarme_dur, "x"), (tela.var_resumo_horas, "0")):
        bom = var._tk.globalgetvar(var._name)
        var.set(valor)
        tela._salvar_config()
        assert "Não salvo" in tela.lbl_status.cget("text") and app_gui.settings == antes
        var.set(bom)
    tela.var_alarme_rep.set("5")
    tela._salvar_config()
    assert app_gui.settings["notificacoes"]["alarme"]["repeticoes"] == 5 and app_gui.settings["notificacoes"]["alarme_ativo"] is True


def test_linha_do_tempo_na_gui(app_gui, raiz_temporaria):
    import json
    pasta = raiz_temporaria / "data"
    pasta.mkdir(exist_ok=True)
    def linha(hora, execucao, evento, **extra):
        return json.dumps({"timestamp": f"2026-12-31 {hora}.000", "level": "INFO", "worker": "MAIN", "execucao_id": execucao,
                           "evento": evento, "message": evento, **extra}) + "\n"
    (pasta / "sigaa_sniper_audit.json").write_text(
        linha("09:00:00", "antiga", "sessao_iniciada") + linha("10:00:00", "nova", "sessao_iniciada")
        + linha("12:00:00", "nova", "tentativa_concluida", tentativa_id="T1", worker="W1"), encoding="utf-8")

    class Motor:
        execucao_id = "nova"

        def tentativas_publicas(self):
            return [{"id": "T1", "etapas": [{"rotulo": "Turma selecionada", "ms": 180.4}]}]
    app_gui._motor = Motor()
    janela = app_gui._telas["dashboard"]._ver_linha_do_tempo()
    janela.update()
    assert janela.cb_execucao.get() == "nova" and len(janela.tree.get_children()) == 2
    janela.tree.selection_set("1")
    janela.update()
    assert "Turma selecionada 180 ms" in janela.lbl.cget("text")
    janela.cb_periodo.set("Última hora")
    janela._mostrar()
    assert len(janela.tree.get_children()) == 1
    janela.cb_execucao.set("antiga")
    janela.recarregar()
    assert janela.dados["execucao_id"] == "antiga"
    janela.destroy()
    app_gui._motor = None
