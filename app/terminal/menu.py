"""
Modo terminal — seções 22-24 do pedido: navegação só por números, sem
parâmetros de linha de comando, sem eco de senha, sem salvar credenciais.
"""
from __future__ import annotations

import asyncio
import getpass
import os
import re
import shutil
import sys
import textwrap

from app.core.config import (
    PADROES_SETTINGS, PRESETS_CARGA, Disciplina, analisar_disciplina, aplicar_segredos_notificacao_salvos, carregar_disciplinas,
    existe_segredos_notificacao_salvos,
    carregar_settings, estimar_carga, interpretar_lote, salvar_disciplinas, salvar_settings, validar_disciplinas,
    validar_settings,
)
from app.core.disclaimer import CONFIRMACOES, TEXTO_COMPLETO
from app.core.departamentos import buscar_departamentos, codigo_conhecido
from app.versao import URL_REPOSITORIO, VERSAO_APP
from app.core.credentials import encerrar_sessao, normalizar_nascimento, obter_sessao
from app.core.diagnostics import (
    checar_conectividade_sigaa, checar_configuracao, checar_dependencias,
    checar_espaco_em_disco, checar_modo_execucao, checar_python, checar_tamanho_dados, gerar_relatorio_texto,
)
from app.core.factory import construir_motor
from app.terminal.teclado import contagem, interativo, ler_escolha, novo_menu, opcao
from app.utils.cleanup import limpar_debug_dumps


def limpar_tela():
    os.system("cls" if os.name == "nt" else "clear")


def cabecalho(titulo: str):
    limpar_tela()
    novo_menu(titulo)
    print("=" * 44)
    print(f"{'SIGAA SNIPER':^44}")
    print(f"{('v' + VERSAO_APP):^44}")
    print("=" * 44)
    if titulo:
        print(f"\n{titulo}\n")


def pausar():
    input("\nPressione ENTER para continuar...")


def mostrar_aviso_legal() -> bool:
    """
    Aviso legal obrigatório (seção 94.8/94.12) — aparece em TODA execução do
    terminal, sem exceção, e não é lembrado entre execuções (nada disso é
    salvo em disco). Devolve True se o usuário aceitou todos os termos.
    """
    while True:
        cabecalho("⚠️  Aviso Legal e Termo de Responsabilidade")
        print("Este software é uma prova de conceito para fins educacionais e de")
        print("pesquisa em engenharia de software — sem vínculo oficial com a UnB/SIGAA.")
        print("Automação pode violar normas institucionais e resultar em bloqueios.")
        print("Você é o único responsável pelo uso. Evite requisições abusivas.\n")
        print("Para continuar, é preciso confirmar TODOS os pontos abaixo:\n")
        for i, (_chave, texto) in enumerate(CONFIRMACOES, start=1):
            print(textwrap.fill(f"{i}. {texto}", width=min(shutil.get_terminal_size().columns - 2, 100),
                                initial_indent="  ", subsequent_indent="     ") + "\n")

        opcao("[1] Aceito todos os termos acima e quero continuar")
        opcao("[2] Ver o texto completo do disclaimer")
        opcao("[3] Sair")
        escolha = ler_escolha(inicial="2")

        if escolha == "1":
            return True
        elif escolha == "2":
            cabecalho("Disclaimer completo")
            print(TEXTO_COMPLETO)
            pausar()
        elif escolha == "3":
            return False
        else:
            print("Opção inválida.")
            pausar()


def _avisar_encerramento_anterior():
    """Seção 54 — mesma lógica da GUI, adaptada ao terminal."""
    from app.core.crash_recovery import verificar_encerramento_anterior
    marcador = verificar_encerramento_anterior()
    if marcador:
        cabecalho("⚠️  Execução anterior não finalizada normalmente")
        print(f"A execução anterior do motor (iniciada em {marcador.get('inicio', '?')}, modo: {marcador.get('modo', '?')})")
        print("não foi encerrada de forma controlada — o programa pode ter sido fechado")
        print("abruptamente ou travado.\n")
        print("Isso NÃO significa que uma matrícula foi confirmada. Se tiver dúvida,")
        print("verifique manualmente no SIGAA.")
        pausar()


def abrir_conforme_preferencia() -> bool:
    """Ao abrir o programa, vai direto para a interface escolhida depois de uma contagem curta
    (padrão: Interface Web). Qualquer tecla leva ao menu; ENTER abre na hora. Devolve True
    quando a interface foi aberta e já terminou — o programa então encerra.

    O aviso legal continua obrigatório: a própria Web e a interface gráfica o mostram."""
    from app.core.esquema import valor_opcao
    settings = carregar_settings()
    modo = valor_opcao(settings, "abertura.modo")
    if modo == "menu" or not interativo():
        return False
    cabecalho("")
    nome = "a Interface Web" if modo == "web" else "a interface gráfica"
    print("  ENTER abre agora · qualquer outra tecla mostra o menu\n")
    if contagem(f"Abrindo {nome} em {{resta}} s...", int(valor_opcao(settings, "abertura.contagem_seg"))) not in (None, "enter"):
        return False
    if modo == "web":
        from app.web.server import executar_interface_web
        executar_interface_web()
    else:
        from app.gui.app import main as gui_main
        gui_main()
    return True


_versao_nova = ""  # preenchido em segundo plano, se a pessoa ligou a verificação ao abrir


def _guardar_versao_nova(r) -> None:
    global _versao_nova
    _versao_nova = f"🔄 Há uma versão nova: {r['ultima']} — {r['url']}\n"


def _resumo_atual() -> str:
    """Uma linha com o que está configurado, para não precisar entrar nas telas."""
    settings = carregar_settings()
    ativas = [d.chave() for d in carregar_disciplinas() if d.ativa]
    quais = ", ".join(ativas[:4]) + (f" e mais {len(ativas) - 4}" if len(ativas) > 4 else "") if ativas else "nenhuma disciplina ativa"
    carga = estimar_carga(settings["num_workers"], settings["intervalo_busca"], len(ativas),
                          settings.get("protecao", {}).get("limite_req_por_seg", 0))
    credenciais = "preenchidas" if obter_sessao().sigaa.preenchida() else "pedidas ao iniciar"
    return f"{_versao_nova}Disciplinas: {quais}\nCarga: {carga['nivel']} · Credenciais: {credenciais}\n"


def menu_opcoes(*secoes: str, titulo: str, settings=None) -> None:
    """Opções descritas em app/core/esquema.py — as mesmas da Web e da interface gráfica."""
    from app.core.esquema import ESQUEMA, SECOES_OPCOES, aplicar_opcoes, opcoes_da_secao, texto_opcao, valor_opcao
    proprio = settings is None
    settings = carregar_settings() if proprio else settings
    lista = opcoes_da_secao(*secoes, todas=True)
    while True:
        cabecalho(titulo)
        for i, o in enumerate(lista, start=1):
            grupo = f"{SECOES_OPCOES[o.secao]} · " if len(secoes) > 1 else ""
            opcao(f"[{i}] {grupo}{o.rotulo}: {texto_opcao(o, valor_opcao(settings, o.chave))}")
        opcao("[V] Voltar")
        escolha = ler_escolha().lower()
        if escolha in ("v", ""):
            return
        if not escolha.isdecimal() or not 1 <= int(escolha) <= len(lista):
            continue
        o = lista[int(escolha) - 1]
        atual = valor_opcao(settings, o.chave)
        if o.ajuda:
            print(f"\n{o.ajuda}")
        if o.tipo == "bool":
            valor = not atual
        elif o.tipo == "escolha":
            chaves = [c for c, _r in o.escolhas]
            valor = chaves[(chaves.index(atual) + 1) % len(chaves)] if atual in chaves else chaves[0]
        else:
            faixa = f"{ESQUEMA[o.chave].minimo:g} a {ESQUEMA[o.chave].maximo:g}" if o.tipo in ("inteiro", "numero") else "HH:MM" if o.tipo == "hora" else "texto"
            valor = input(f"\n{o.rotulo} ({faixa}, ENTER mantém {atual}): ").strip()
            if not valor:
                continue
        novos, problemas = aplicar_opcoes(settings, {o.chave: valor})
        if problemas:
            print("\n❌ " + "\n❌ ".join(problemas))
            pausar()
            continue
        settings.update(novos)
        if proprio:
            salvar_settings(settings)


def _sem_derrubar(acao) -> None:
    """Um erro inesperado numa opção volta ao menu, em vez de fechar o programa."""
    try:
        acao()
    except Exception as e:
        print(f"\n❌ Algo deu errado nesta opção ({type(e).__name__}: {e}).\nO programa continua aberto. Se repetir, gere o pacote de suporte em Diagnóstico.")
        pausar()


def menu_principal():
    from app.core import auditoria
    auditoria.definir_origem("terminal")
    if not mostrar_aviso_legal():
        auditoria.registrar("aviso_recusado")
        print("\nVocê optou por não aceitar os termos. Encerrando.")
        sys.exit(0)
    auditoria.registrar_aceite_aviso()

    limpar_debug_dumps(manter=carregar_settings()["logs"]["arquivos_mantidos"])
    # Mesmo comportamento da GUI: segredos de notificação salvos (opt-in) são
    # carregados na sessão — antes o terminal os ignorava silenciosamente.
    aplicar_segredos_notificacao_salvos(obter_sessao().notificacao)
    try:
        from app.core.operacoes_academicas import reconciliar_apos_reinicio
        reconciliar_apos_reinicio()
    except Exception:
        pass
    _avisar_encerramento_anterior()
    from app.core.distribuicao import verificar_ao_abrir
    verificar_ao_abrir(carregar_settings(), _guardar_versao_nova)
    from app.core.configuracao_inicial import primeira_execucao
    if interativo() and primeira_execucao(carregar_settings(), carregar_disciplinas()):
        from app.terminal.assistente_inicial import configuracao_inicial
        _sem_derrubar(configuracao_inicial)
    while True:
        cabecalho("")
        print(_resumo_atual())
        opcao("[0] 🌐 Interface Web  ★ RECOMENDADO — abre no navegador")
        opcao("[1] Interface gráfica")
        opcao("[2] Matrícula automática")
        opcao("[3] Somente monitoramento")
        opcao("[4] Configurações")
        opcao("[5] Diagnóstico")
        opcao("[7] 🎓 Demonstração (SIGAA simulado, sem login — para aprender e testar notificações)")
        opcao("[8] 🧭 Catálogo, Planejamento, Minha Matrícula e Benchmarks")
        opcao("[6] Sair")
        escolha = ler_escolha()

        if escolha == "7":
            fluxo_demonstracao()
        elif escolha == "8":
            _sem_derrubar(menu_academico_v7)
        elif escolha == "0":
            from app.web.server import executar_interface_web
            executar_interface_web()
        elif escolha == "1":
            from app.gui.app import main as gui_main
            gui_main()
        elif escolha == "2":
            fluxo_execucao("matricula")
        elif escolha == "3":
            fluxo_execucao("monitoramento")
        elif escolha == "4":
            _sem_derrubar(menu_configuracoes)
        elif escolha == "5":
            _sem_derrubar(menu_diagnostico)
        elif escolha == "6":
            encerrar_sessao()
            print("\nEncerrando. Credenciais apagadas da memória. Até mais!")
            sys.exit(0)
        else:
            print("Opção inválida.")
            pausar()


# ── Credenciais (nunca salvas) ──────────────────────────────────────────

def pedir_credenciais():
    sessao = obter_sessao()
    cabecalho("Credenciais do SIGAA")
    print("Suas credenciais NÃO são salvas em nenhum arquivo — só ficam em")
    print("memória durante esta execução e são apagadas ao sair.\n")

    sessao.sigaa.usuario = input("Matrícula: ").strip()
    sessao.sigaa.senha = getpass.getpass("Senha (não aparece na tela): ")
    while True:
        from app.core.validadores import normalizar_cpf
        sessao.sigaa.cpf = normalizar_cpf(input("CPF (com ou sem pontos, ex: 123.456.789-09): "))
        sessao.sigaa.nascimento = normalizar_nascimento(input("Data de nascimento — DD/MM/AAAA (ex: 01/02/2003): "))
        problemas = sessao.sigaa.problemas()
        if not problemas:
            from app.core import auditoria
            auditoria.registrar("credenciais_preenchidas")
            return
        # Mesma regra da GUI e da Web: com CPF/data errados, cada vaga viraria
        # uma confirmação recusada pelo SIGAA.
        print("\n⚠️  Confira os dados:")
        for p in problemas:
            print(f"  • {p}")
        if input("\nDigitar CPF e data de novo? [S/n]: ").strip().lower() == "n":
            print("A execução não será iniciada enquanto houver problema nas credenciais.")
            return


# ── Departamento (busca) ─────────────────────────────────────────────────

def pedir_departamento() -> int:
    """Busca por nome em vez de exigir que o usuário já saiba o número de cor.
    Seções 11-15: o código pode mudar, então sempre avisamos quando não é
    reconhecido em vez de aceitar cegamente."""
    print(
        "\nAtenção: o código do departamento pode mudar — quem define esse número é\n"
        "o SIGAA, não este programa. Se parar de funcionar, consulte\n"
        "https://sigaa.unb.br/sigaa/public/turmas/listar.jsf (ver docs/GUIA_DE_USO.md).\n"
    )
    termo = input("Código do departamento, parte do nome para buscar, ou L para ver a lista completa: ").strip()
    if not termo:
        return 0
    if termo.lower() == "l":
        return _listar_departamentos_paginado()

    if termo.isdecimal():
        codigo = int(termo)
        if not codigo_conhecido(codigo):
            print(f"⚠️  Código {codigo} não está na lista de referência conhecida (pode ser novo, ou a lista desatualizada).")
            if input("Usar mesmo assim? [s/N]: ").strip().lower() != "s":
                return 0
        return codigo

    encontrados = buscar_departamentos(termo)[:15]
    if not encontrados:
        print("Nenhum departamento encontrado com esse termo.")
        return 0

    for i, d in enumerate(encontrados, start=1):
        opcao(f"[{i}] {d.codigo} — {d.nome}")
    escolha = input("\nEscolha o número do departamento (ENTER para cancelar): ").strip()
    if escolha.isdecimal() and 1 <= int(escolha) <= len(encontrados):
        return encontrados[int(escolha) - 1].codigo
    return 0


def _listar_departamentos_paginado() -> int:
    """Desde a 6.1.0: a lista completa, 20 por página, escolhida pelo número."""
    from app.core.departamentos import info_lista, listar_departamentos
    todos = listar_departamentos()
    print(f"\n{info_lista()['texto']}")
    inicio = 0
    while True:
        pagina = todos[inicio:inicio + 20]
        for i, d in enumerate(pagina, start=inicio + 1):
            opcao(f"[{i:>3}] {d.codigo:>5} — {d.nome}")
        opcoes = "número para escolher" + (" · ENTER próxima página" if inicio + 20 < len(todos) else "") + " · V voltar"
        escolha = input(f"\n{opcoes}: ").strip().lower()
        if escolha == "v":
            return 0
        if not escolha:
            if inicio + 20 >= len(todos):
                return 0
            inicio += 20
            continue
        if escolha.isdecimal() and 1 <= int(escolha) <= len(todos):
            d = todos[int(escolha) - 1]
            print(f"✔ {d.codigo} — {d.nome}")
            return d.codigo


def _pedir_grupo_e_prioridade(grupo_atual: str = "", prioridade_atual: str = "normal") -> tuple:
    """Grupo e prioridade com ajuda sob demanda (digite ? para ver como funciona)."""
    from app.core.textos import RESUMO_GRUPO, RESUMO_PRIORIDADE, TEXTO_AJUDA_GRUPO, TEXTO_AJUDA_PRIORIDADE
    print(f"\nGrupo de alternativas: {RESUMO_GRUPO}")
    while True:
        grupo = input(f"Grupo (ENTER = {grupo_atual or 'nenhum'}, - = nenhum, ? = como funciona): ").strip()
        if grupo == "?":
            print("\n" + TEXTO_AJUDA_GRUPO + "\n")
            continue
        grupo = "" if grupo == "-" else (grupo[:40] or grupo_atual)
        break
    print(f"Prioridade: {RESUMO_PRIORIDADE}")
    while True:
        p = input(f"Prioridade [a]lta / [n]ormal / [b]aixa (ENTER = {prioridade_atual}, ? = como funciona): ").strip().lower()
        if p == "?":
            print("\n" + TEXTO_AJUDA_PRIORIDADE + "\n")
            continue
        return grupo, {"a": "alta", "b": "baixa", "n": "normal"}.get(p[:1], prioridade_atual)


# ── Disciplinas ──────────────────────────────────────────────────────────

def menu_disciplinas():
    disciplinas = carregar_disciplinas()
    while True:
        cabecalho("Disciplinas configuradas")
        if not disciplinas:
            print("(nenhuma disciplina cadastrada ainda)\n")
        for i, d in enumerate(disciplinas, start=1):
            status = "ativa" if d.ativa else "inativa"
            opcao(f"[{i}] {d.codigo} — Turma {d.turma} (depto {d.departamento}) [{status}]")

        opcao(f"[{len(disciplinas) + 1}] Adicionar disciplina")
        opcao(f"[{len(disciplinas) + 2}] Remover disciplina")
        opcao(f"[{len(disciplinas) + 3}] Ativar/Desativar disciplina")
        opcao(f"[{len(disciplinas) + 4}] Continuar")
        opcao(f"[{len(disciplinas) + 5}] Adicionar várias de uma vez (colar lista)")
        opcao(f"[{len(disciplinas) + 6}] Editar disciplina")

        escolha = ler_escolha()
        if not escolha.isdecimal():
            continue
        n = int(escolha)

        if 1 <= n <= len(disciplinas):
            d = disciplinas[n - 1]
            cabecalho(f"{d.chave()} {('— ' + d.nome) if d.nome else ''}")
            opcao(f"[1] {'Desativar' if d.ativa else 'Ativar'}")
            opcao("[2] Editar")
            opcao("[3] Remover")
            opcao("[V] Voltar")
            acao = ler_escolha().lower()
            if acao == "1":
                d.ativa = not d.ativa
                salvar_disciplinas(disciplinas)
            elif acao == "2":
                _editar_disciplina(disciplinas, n - 1)
            elif acao == "3":
                disciplinas.pop(n - 1)
                salvar_disciplinas(disciplinas)
        elif n == len(disciplinas) + 1:
            codigo = input("Código da disciplina (ex: FGA0211): ").strip().upper()
            turma = input("Turma (ex: 01): ").strip()
            depto = pedir_departamento()
            grupo, prioridade = _pedir_grupo_e_prioridade()
            if codigo and turma and depto:
                nova = Disciplina(codigo=codigo, turma=turma, departamento=depto, grupo=grupo, prioridade=prioridade)
                if _confirmar_disciplina(nova, disciplinas):
                    disciplinas.append(nova)
                    salvar_disciplinas(disciplinas)
        elif n == len(disciplinas) + 2:
            idx = input("Número da disciplina a remover: ").strip()
            if idx.isdecimal() and 1 <= int(idx) <= len(disciplinas):
                disciplinas.pop(int(idx) - 1)
                salvar_disciplinas(disciplinas)
        elif n == len(disciplinas) + 3:
            idx = input("Número da disciplina para ativar/desativar: ").strip()
            if idx.isdecimal() and 1 <= int(idx) <= len(disciplinas):
                disciplinas[int(idx) - 1].ativa = not disciplinas[int(idx) - 1].ativa
                salvar_disciplinas(disciplinas)
        elif n == len(disciplinas) + 4:
            return disciplinas
        elif n == len(disciplinas) + 5:
            novas = cadastrar_em_lote(disciplinas)
            if novas:
                disciplinas.extend(novas)
                salvar_disciplinas(disciplinas)
        elif n == len(disciplinas) + 6:
            idx = input("Número da disciplina a editar: ").strip()
            if idx.isdecimal() and 1 <= int(idx) <= len(disciplinas):
                _editar_disciplina(disciplinas, int(idx) - 1)


def _editar_disciplina(disciplinas, i: int) -> None:
    """Sugestão 013: editar pelo terminal (ENTER mantém cada campo)."""
    d = disciplinas[i]
    print("\nENTER mantém o valor atual.")
    codigo = input(f"Código [{d.codigo}]: ").strip().upper() or d.codigo
    turma = input(f"Turma [{d.turma}]: ").strip() or d.turma
    trocar = input(f"Departamento [{d.departamento}] — trocar? (s/N): ").strip().lower() == "s"
    depto = pedir_departamento() if trocar else d.departamento
    grupo, prioridade = _pedir_grupo_e_prioridade(d.grupo, d.prioridade)
    nova = Disciplina(codigo=codigo, turma=turma, departamento=depto, ativa=d.ativa, professor=d.professor,
                      grupo=grupo, prioridade=prioridade)
    outras = disciplinas[:i] + disciplinas[i + 1:]
    if _confirmar_disciplina(nova, outras):
        disciplinas[i] = nova
        salvar_disciplinas(disciplinas)
        print(f"✅ {nova.chave()} atualizada.")
        pausar()


def _confirmar_disciplina(nova: Disciplina, existentes) -> bool:
    """Mesma regra da GUI e da Web: erros impedem salvar, avisos pedem confirmação.
    O aviso de departamento desconhecido já foi confirmado em pedir_departamento()."""
    erros, avisos = analisar_disciplina(nova, existentes)
    avisos = [a for a in avisos if "código de departamento" not in a]
    if erros:
        print()
        for e in erros:
            print(f"❌ {e}")
        pausar()
        return False
    if avisos:
        print()
        for a in avisos:
            print(f"⚠️  {a}")
        return input("\nSalvar mesmo assim? [s/N]: ").strip().lower() == "s"
    return True


def cadastrar_em_lote(existentes):
    """Sugestão 005 no terminal: colar várias linhas, ver a prévia e confirmar."""
    from app.core.textos import TEXTO_AJUDA_LOTE
    cabecalho("Adicionar várias disciplinas")
    print(TEXTO_AJUDA_LOTE)
    print("\nCole as linhas abaixo e termine com uma linha vazia:\n")
    linhas = []
    while True:
        linha = input()
        if not linha.strip():
            break
        linhas.append(linha)
    itens = interpretar_lote("\n".join(linhas), existentes)
    if not itens:
        print("Nenhuma linha informada.")
        pausar()
        return []
    print("\nPré-visualização:")
    for it in itens:
        rotulo = it["disciplina"].chave() if it["disciplina"] else it["texto"]
        if it["erros"]:
            print(f"  ❌ linha {it['linha']}: {rotulo} — {it['erros'][0]}")
        elif it["avisos"]:
            print(f"  ⚠️  linha {it['linha']}: {rotulo} — {it['avisos'][0]}")
        else:
            print(f"  ✅ linha {it['linha']}: {rotulo}")
    validos = [it["disciplina"] for it in itens if it["disciplina"] and not it["erros"]]
    if not validos:
        print("\nNenhuma linha válida para adicionar.")
        pausar()
        return []
    if input(f"\nAdicionar {len(validos)} disciplina(s) válida(s)? [s/N]: ").strip().lower() != "s":
        return []
    return validos


# ── Execução (matrícula ou monitoramento) ───────────────────────────────

def fluxo_demonstracao():
    """Sugestão 077: o fluxo inteiro contra um SIGAA simulado (nenhuma requisição sai do computador)."""
    cabecalho("🎓 Demonstração — SIGAA simulado")
    print("Nada aqui fala com o SIGAA de verdade: login, busca e matrícula são simulados neste")
    print("computador. As credenciais são fictícias, o DRY RUN fica sempre ligado e nada vai para")
    print("o histórico. Vagas aparecem ao acaso. Notificações ligadas chegam com [DEMONSTRAÇÃO].\n")
    settings = carregar_settings()
    disciplinas = carregar_disciplinas()
    if not any(d.ativa for d in disciplinas):
        print("(sem disciplinas ativas — usando FGA0211-01 e MAT0025-02 de exemplo)")
    modo = input("[1] Matrícula automática (DRY RUN) · [2] Somente monitoramento (ENTER = 1): ").strip()
    settings["modo"] = "monitoramento" if modo == "2" else "matricula"
    print("\nDurante a execução: [Q] parar · [D] painel/linhas de log · [P] pausar/retomar")
    input("Pressione ENTER para iniciar a demonstração...")
    from app.terminal.acompanhamento import acompanhar_execucao
    motor = construir_motor(settings, obter_sessao(), disciplinas, demo=True)
    erro = acompanhar_execucao(motor)
    print(f"\n❌ A demonstração terminou com erro: {erro}" if erro else "\nDemonstração encerrada.")
    if getattr(motor, "resumo", None):
        from app.core.relatorios import texto_relatorio
        print("\n" + texto_relatorio(motor.resumo))
        print("\n(demonstração: este resumo não foi guardado no histórico)")
    pausar()


def fluxo_execucao(modo: str):
    sessao = obter_sessao()
    if not sessao.sigaa.preenchida() or sessao.sigaa.problemas():
        pedir_credenciais()
    problemas_cred = sessao.sigaa.problemas()
    if not sessao.sigaa.preenchida() or problemas_cred:
        print("\nCredenciais incompletas ou com problema — corrija em Configurações → Credenciais:")
        for p in problemas_cred:
            print(f"  • {p}")
        pausar()
        return

    disciplinas = menu_disciplinas()
    if not any(d.ativa for d in disciplinas):
        print("\nNenhuma disciplina ativa. Volte ao menu de disciplinas e ative pelo menos uma.")
        pausar()
        return

    settings = carregar_settings()
    settings["modo"] = modo

    if modo == "matricula":
        cabecalho("Modo Matrícula Automática")
        resposta = input("Ativar modo de teste (DRY RUN — não confirma matrícula de verdade)? [S/n]: ").strip().lower()
        settings["dry_run"] = resposta != "n"
    else:
        cabecalho("Modo Somente Monitoramento")
        print("Este modo apenas avisa quando encontrar vaga — nunca tenta matricular sozinho.")
        settings["dry_run"] = True

    problemas = validar_settings(settings) + validar_disciplinas(disciplinas)
    if problemas:
        print("\nConfiguração inválida — corrija antes de iniciar:")
        for p in problemas:
            print(f"  • {p}")
        pausar()
        return

    salvar_settings(settings)

    carga = estimar_carga(settings["num_workers"], settings["intervalo_busca"], sum(1 for d in disciplinas if d.ativa),
                          settings.get("protecao", {}).get("limite_req_por_seg", 0))
    print(f"\nCarga estimada: {carga['texto']}")
    if carga["alerta"]:
        print(f"⚠️  {carga['alerta']}")
    print("\nDurante a execução: [Q] parar com segurança · [D] alternar painel/linhas de log")
    if settings.get("agendar_inicio"):
        print(f"⏳ Início agendado para {settings['agendar_inicio']} (mude em Configurações → Horários).")
    if not settings["dry_run"]:
        print("\n⚠️  MATRÍCULA REAL: ao achar vaga, o programa confirma a matrícula na sua conta do SIGAA.")
        if input("Digite SIM para iniciar (qualquer outra coisa cancela): ").strip().upper() != "SIM":
            print("Nada foi iniciado.")
            pausar()
            return
    else:
        input("Pressione ENTER para iniciar...")

    from app.terminal.acompanhamento import acompanhar_execucao
    motor = construir_motor(settings, sessao, disciplinas)
    erro = acompanhar_execucao(motor)
    if erro:
        print(f"\n❌ A execução terminou com erro: {erro}")
    else:
        print("\nExecução encerrada.")
    if getattr(motor, "resumo", None):
        from app.core.relatorios import texto_relatorio
        print("\n" + texto_relatorio(motor.resumo))
        print("\n(uma cópia deste resumo fica em data/relatorios/)")
    pausar()


# ── Configurações ────────────────────────────────────────────────────────

def menu_configuracoes():
    mais = False
    while True:
        # O essencial primeiro; o que quase ninguém precisa mudar fica em "Mais opções".
        if not mais:
            cabecalho("Configurações")
            opcao("[1] Credenciais do SIGAA")
            opcao("[2] Disciplinas")
            opcao("[3] Notificações")
            opcao("[4] Velocidade das buscas")
            opcao("[8] Horários: início e término automáticos, janela diária e verificação prévia")
            opcao("[14] Limite de matrículas e o que abrir ao iniciar o programa")
            opcao("[M] Mais opções (perfis, backup, proteção, alertas, aparência...)")
            opcao("[7] Voltar")
        else:
            cabecalho("Configurações — mais opções")
            opcao("[20] Refazer a configuração inicial")
            opcao("[9] Perfis (cenários prontos)")
            opcao("[11] Exportar / importar configuração (backup, sem credenciais)")
            opcao("[12] Restaurar configurações padrão")
            opcao("[18] Voltar a uma versão anterior das configurações ou disciplinas")
            opcao("[15] Proteção de carga e ritmo das buscas")
            opcao("[16] Alertas de problema")
            opcao("[17] Histórico, painéis, aparência e atualizações")
            opcao("[13] Interface Web e arquivos de log")
            opcao("[10] Atualizar a lista de departamentos")
            opcao("[19] Endereços do SIGAA")
            opcao("[6] Recursos experimentais")
            opcao("[5] Sobre, repositório oficial e atalho na Área de Trabalho")
            opcao("[V] Voltar")
        escolha = ler_escolha().upper()

        if escolha in ("M", "V"):
            mais = escolha == "M"
        elif escolha == "14":
            menu_opcoes("execucao", "abertura", titulo="Execução e abertura")
        elif escolha == "15":
            menu_opcoes("protecao", titulo="Proteção de carga e ritmo")
        elif escolha == "16":
            menu_opcoes("alertas", titulo="Alertas de problema")
        elif escolha == "17":
            menu_opcoes("historico", "aparencia", "atualizacoes", titulo="Histórico, painéis, aparência e versão nova")
        elif escolha == "20":
            from app.terminal.assistente_inicial import configuracao_inicial
            configuracao_inicial()
        elif escolha == "18":
            menu_versoes_config()
        elif escolha == "19":
            menu_enderecos()
        elif escolha == "8":
            menu_agendamento()
        elif escolha == "9":
            menu_perfis()
        elif escolha == "11":
            menu_exportar_importar()
        elif escolha == "12":
            menu_restaurar_padroes()
        elif escolha == "13":
            menu_opcoes("web", "registros", titulo="Interface Web e arquivos de log")
        elif escolha == "10":
            from app.core.departamentos import atualizar_departamentos, info_lista
            print("\nConsultando a página pública do SIGAA (sem login)...")
            try:
                r = atualizar_departamentos()
                print(f"✅ Lista atualizada: {r['quantidade']} unidades ({r['novos']} nova(s), {r['removidos']} removida(s)).")
            except ValueError as e:
                print(f"❌ {e}")
            print(info_lista()["texto"])
            pausar()
        elif escolha == "1":
            pedir_credenciais()
            pausar()
        elif escolha == "2":
            menu_disciplinas()
        elif escolha == "3":
            menu_notificacoes()
        elif escolha == "4":
            menu_avancado()
        elif escolha == "5":
            menu_sobre()
        elif escolha == "6":
            menu_experimental()
        elif escolha == "7":
            return


def menu_agendamento():
    """Fase 4 no terminal: término (035), janela diária (035), relógio do SIGAA (038), verificação prévia (040)."""
    from app.core.regras import DIAS, descrever_janela
    settings = carregar_settings()
    janela = dict(settings.get("janela") or {})
    cabecalho("Início, término, janela, relógio e verificação prévia")
    print(f"Início automático atual: {settings.get('agendar_inicio') or 'nenhum (começa na hora)'}")
    print(f"Término automático atual: {settings.get('agendar_fim') or 'nenhum'}")
    print(f"Janela diária atual: {descrever_janela(janela)}")
    print(f"Relógio do SIGAA no agendamento: {'sim' if settings.get('agendamento_relogio_sigaa') else 'não'}")
    print(f"Verificação prévia: {'sim' if settings.get('verificacao_previa', True) else 'não'}\n")
    inicio = input("Começar automaticamente em (DD/MM/AAAA HH:MM:SS, '-' para nenhum, ENTER mantém): ").strip()
    if inicio:
        settings["agendar_inicio"] = None if inicio == "-" else inicio
    fim = input("Encerrar automaticamente em (DD/MM/AAAA HH:MM:SS, '-' para nenhum, ENTER mantém): ").strip()
    if fim == "-":
        settings["agendar_fim"] = None
    elif fim:
        settings["agendar_fim"] = fim
    resposta = input("Rodar só numa janela diária? [s/n, ENTER mantém]: ").strip().lower()
    if resposta in ("s", "n"):
        janela["ativa"] = resposta == "s"
    if janela.get("ativa"):
        janela["inicio"] = input(f"Início (HH:MM) [{janela.get('inicio', '07:00')}]: ").strip() or janela.get("inicio", "07:00")
        janela["fim"] = input(f"Fim (HH:MM) [{janela.get('fim', '23:00')}]: ").strip() or janela.get("fim", "23:00")
        texto_dias = input("Dias (ex: seg,ter,qua,qui,sex; ENTER mantém): ").strip().lower()
        if texto_dias:
            janela["dias"] = sorted({DIAS.index(d.strip()[:3]) for d in texto_dias.split(",") if d.strip()[:3] in DIAS})
    settings["janela"] = {**{"ativa": False, "inicio": "07:00", "fim": "23:00", "dias": list(range(7))}, **janela}
    resposta = input("Agendar pelo relógio do SIGAA? [s/n, ENTER mantém]: ").strip().lower()
    if resposta in ("s", "n"):
        settings["agendamento_relogio_sigaa"] = resposta == "s"
    resposta = input("Verificar login e disciplinas antes de começar? [s/n, ENTER mantém]: ").strip().lower()
    if resposta in ("s", "n"):
        settings["verificacao_previa"] = resposta == "s"
    problemas = validar_settings(settings)
    if problemas:
        print("\nNão salvo — corrija:")
        for p in problemas:
            print(f"  • {p}")
    else:
        salvar_settings(settings)
        print(f"\nSalvo. Janela: {descrever_janela(settings['janela'])}.")
    pausar()


def menu_experimental():
    from app.experimental import listar_experimentos

    while True:
        cabecalho("⚠️  Área Experimental")
        print("Recursos alternativos encontrados nas versões antigas do projeto.")
        print("Não fazem parte do caminho principal validado — use só para testar.\n")

        experimentos = listar_experimentos()
        for i, exp in enumerate(experimentos, start=1):
            opcao(f"[{i}] {exp.nome}  [{exp.status}]")
        opcao(f"[{len(experimentos) + 1}] Voltar")

        escolha = ler_escolha()
        if not escolha.isdecimal():
            continue
        n = int(escolha)
        if n == len(experimentos) + 1:
            return
        if 1 <= n <= len(experimentos):
            exp = experimentos[n - 1]
            cabecalho(exp.nome)
            print(exp.descricao + "\n")
            print(f"Origem: {exp.origem}")
            print(f"Dependências: {', '.join(exp.dependencias) or 'nenhuma'}")
            print(f"Riscos/limitações: {exp.riscos}\n")
            opcao("[1] Executar (com confirmação)")
            opcao("[2] Ver guia de instalação")
            opcao("[3] Voltar")
            sub = ler_escolha()
            if sub == "1":
                if input("\nTem certeza que quer executar este recurso experimental? [s/N]: ").strip().lower() == "s":
                    if exp.executar:
                        try:
                            print("\n" + exp.executar())
                        except Exception as e:
                            print(f"\n❌ O experimento falhou (isso é esperado às vezes): {e}")
                pausar()
            elif sub == "2":
                print("\n" + (exp.guia_instalacao or "Nenhuma instalação adicional necessária."))
                pausar()


def pedir_webhook(atual: str = "") -> tuple:
    """(formato, url). ENTER mantém a URL que já estava em uso."""
    from app.core.textos import TEXTO_AJUDA_WEBHOOK
    formato = input("Formato [D]iscord, [S]lack ou [J]SON (ENTER = Discord): ").strip().lower()
    manter = "; ENTER mantém a atual" if atual else ""
    url = input(f"URL do webhook (https://…, fica só em memória{manter}; ? = como configurar): ").strip()
    if url == "?":
        print("\n" + TEXTO_AJUDA_WEBHOOK + "\n")
        url = input("URL do webhook: ").strip()
    return {"s": "slack", "j": "json"}.get(formato, "discord"), url or atual


def pedir_email(atual: dict, senha_atual: str = "") -> tuple:
    """(configuração SMTP, senha). ENTER mantém cada valor que já estava em uso."""
    email = {**{"servidor": "", "porta": 587, "usuario": "", "destinatario": "", "seguranca": "starttls"}, **atual}
    email["servidor"] = input(f"Servidor SMTP [{email['servidor']}]: ").strip() or email["servidor"]
    seguranca = input("Segurança [1] STARTTLS (587) · [2] SSL (465) (ENTER = 1): ").strip()
    email["seguranca"] = "ssl" if seguranca == "2" else "starttls"
    email["porta"] = 465 if email["seguranca"] == "ssl" else 587
    email["usuario"] = input(f"Usuário (seu e-mail) [{email['usuario']}]: ").strip() or email["usuario"]
    email["destinatario"] = input(f"Enviar para [{email['destinatario'] or email['usuario']}]: ").strip() \
        or email["destinatario"] or email["usuario"]
    email["remetente"] = input("Remetente (opcional — ENTER usa o usuário): ").strip()
    senha = getpass.getpass("Senha do e-mail (Gmail/Outlook: senha de app; fica só em memória): ")
    return email, senha or senha_atual


def menu_notificacoes():
    import asyncio as _asyncio
    from app.notifications.alarm import testar_alarme
    from app.notifications.ntfy import testar_ntfy
    from app.notifications.telegram import testar_telegram

    settings = carregar_settings()
    sessao = obter_sessao()
    cfg = settings["notificacoes"]

    while True:
        cabecalho("Notificações (opcional — o programa funciona sem nenhuma)")
        opcao(f"[1] Telegram: {'ATIVO' if cfg['telegram_ativo'] else 'desativado'}")
        opcao(f"[2] ntfy: {'ATIVO' if cfg['ntfy_ativo'] else 'desativado'}")
        opcao(f"[3] Alarme sonoro: {'ATIVO' if cfg['alarme_ativo'] else 'desativado'}")
        opcao(f"[7] Notificação do Windows: {'ATIVA' if cfg.get('windows_ativo') else 'desativada'}")
        opcao(f"[8] Webhook (Discord/Slack/JSON): {'ATIVO' if cfg.get('webhook_ativo') else 'desativado'}")
        opcao(f"[9] E-mail (SMTP): {'ATIVO' if cfg.get('email_ativo') else 'desativado'}")
        opcao("[4] Testar canais habilitados")
        opcao("[6] Quais eventos notificar e resumo periódico")
        opcao(f"[10] Guardar os tokens/senhas neste computador ({'salvos' if existe_segredos_notificacao_salvos() else 'não salvos'})")
        opcao("[11] Quando avisar: repetição, horário silencioso e link do SIGAA")
        opcao("[12] Comandos pelo Telegram (/status, /pausar...)")
        opcao("[5] Salvar e voltar")
        escolha = ler_escolha()

        if escolha == "1":
            cfg["telegram_ativo"] = not cfg["telegram_ativo"]
            if cfg["telegram_ativo"]:
                sessao.notificacao.telegram_token = input("Bot Token: ").strip()
                sessao.notificacao.telegram_chat_id = input("Chat ID: ").strip()
        elif escolha == "2":
            cfg["ntfy_ativo"] = not cfg["ntfy_ativo"]
            if cfg["ntfy_ativo"]:
                sessao.notificacao.ntfy_topic = input("Tópico do ntfy: ").strip()
                servidor = input(f"Servidor do ntfy (ENTER = {sessao.notificacao.ntfy_servidor}): ").strip()
                if servidor.startswith("https://"):
                    sessao.notificacao.ntfy_servidor = servidor
        elif escolha in ("11", "12"):
            menu_opcoes("avisos" if escolha == "11" else "telegram", settings=settings,
                        titulo="Quando avisar" if escolha == "11" else "Comandos pelo Telegram")
            cfg = settings["notificacoes"]
        elif escolha == "3":
            cfg["alarme_ativo"] = not cfg["alarme_ativo"]
        elif escolha == "10":
            from app.core.cofre import descricao_armazenamento
            from app.core.config import apagar_segredos_notificacao, salvar_segredos_notificacao
            if existe_segredos_notificacao_salvos():
                if input("Apagar os tokens/senhas salvos neste computador? (s/N): ").strip().lower() == "s":
                    apagar_segredos_notificacao()
                    print("✅ Apagados.")
            else:
                print(f"\nOs segredos de notificação serão {descricao_armazenamento()}.")
                if input("Guardar neste computador? (s/N): ").strip().lower() == "s":
                    n = sessao.notificacao
                    salvar_segredos_notificacao(n.telegram_token, n.telegram_chat_id, n.ntfy_topic, n.ntfy_servidor,
                                                n.webhook_url, n.email_senha)
                    print("✅ Guardados.")
            pausar()
        elif escolha == "7":
            cfg["windows_ativo"] = not cfg.get("windows_ativo", False)
        elif escolha == "8":
            cfg["webhook_ativo"] = not cfg.get("webhook_ativo", False)
            if cfg["webhook_ativo"]:
                from app.core.validadores import problema_url_webhook
                cfg["webhook_formato"], url = pedir_webhook()
                if problema_url_webhook(url):
                    print(f"❌ {problema_url_webhook(url)} Webhook desativado.")
                    cfg["webhook_ativo"] = False
                    pausar()
                else:
                    sessao.notificacao.webhook_url = url
        elif escolha == "9":
            cfg["email_ativo"] = not cfg.get("email_ativo", False)
            if cfg["email_ativo"]:
                email, senha = pedir_email(cfg.get("email") or {})
                from app.core.validadores import problemas_email_cfg
                problemas = problemas_email_cfg(email, senha)
                if problemas:
                    print("\n❌ E-mail não ativado — revise:")
                    for p in problemas:
                        print(f"  • {p}")
                    cfg["email_ativo"] = False
                    pausar()
                else:
                    cfg["email"] = email
                    sessao.notificacao.email_senha = senha
        elif escolha == "4":
            print()
            if cfg["telegram_ativo"] and sessao.notificacao.telegram_configurado():
                try:
                    _asyncio.run(testar_telegram(sessao.notificacao.telegram_token, sessao.notificacao.telegram_chat_id))
                    print("Telegram: OK")
                except Exception as e:
                    print(f"Telegram: falhou ({e})")
            if cfg["ntfy_ativo"] and sessao.notificacao.ntfy_configurado():
                try:
                    _asyncio.run(testar_ntfy(sessao.notificacao.ntfy_topic, sessao.notificacao.ntfy_servidor))
                    print("ntfy: OK")
                except Exception as e:
                    print(f"ntfy: falhou ({e})")
            if cfg["alarme_ativo"]:
                try:
                    _asyncio.run(testar_alarme(cfg["alarme"]["repeticoes"], min(3, cfg["alarme"]["duracao_seg"])))
                    print("Alarme: OK (tocado)")
                except Exception as e:  # ex: computador sem dispositivo de som
                    print(f"Alarme: falhou ({e})")
            from app.notifications import windows as windows_notif
            from app.notifications.email import configurado as email_ok, testar_email
            from app.notifications.webhook import testar_webhook
            extras = []
            if cfg.get("windows_ativo") and windows_notif.disponivel():
                extras.append(("Windows", windows_notif.testar_windows))
            if cfg.get("webhook_ativo") and sessao.notificacao.webhook_configurado():
                extras.append(("Webhook", lambda: testar_webhook(sessao.notificacao.webhook_url, cfg.get("webhook_formato", "discord"))))
            if cfg.get("email_ativo") and email_ok(cfg.get("email") or {}, sessao.notificacao.email_senha):
                extras.append(("E-mail", lambda: testar_email(cfg["email"], sessao.notificacao.email_senha)))
            for nome, fabrica in extras:
                try:
                    _asyncio.run(fabrica())
                    print(f"{nome}: OK")
                except Exception as e:
                    print(f"{nome}: falhou ({e})")
            pausar()
        elif escolha == "6":
            from app.core.textos import ROTULOS_EVENTOS_NOTIFICACAO
            chaves = list(ROTULOS_EVENTOS_NOTIFICACAO)
            while True:
                cabecalho("Quais eventos notificar")
                for i, chave in enumerate(chaves, start=1):
                    opcao(f"[{i}] [{'x' if cfg['eventos'].get(chave) else ' '}] {ROTULOS_EVENTOS_NOTIFICACAO[chave]}")
                opcao(f"[H] Resumo periódico a cada {cfg.get('resumo_intervalo_horas', 6)} hora(s)")
                opcao("[V] Voltar")
                escolhida = ler_escolha("Número para ligar/desligar").lower()
                if escolhida == "v" or not escolhida:
                    break
                if escolhida == "h":
                    try:
                        horas = float(input("Intervalo em horas (0,5 a 48): ").strip().replace(",", "."))
                    except ValueError:
                        horas = -1
                    if 0.5 <= horas <= 48:
                        cfg["resumo_intervalo_horas"] = horas
                    else:
                        print("❌ Valor fora do intervalo — mantido o anterior.")
                        pausar()
                elif escolhida.isdecimal() and 1 <= int(escolhida) <= len(chaves):
                    chave = chaves[int(escolhida) - 1]
                    cfg["eventos"][chave] = not cfg["eventos"].get(chave, False)
        elif escolha == "5":
            salvar_settings(settings)
            return


def menu_sobre():
    from app.core.shortcut import GUIA_MANUAL, criar_atalho_area_trabalho, suportado

    while True:
        cabecalho("Sobre / Repositório oficial")
        print(f"SIGAA Sniper v{VERSAO_APP}\n")
        print("Este é um pacote distribuível do projeto. Para atualizações, correções,")
        print("melhorias e versões futuras, consulte o repositório oficial:\n")
        print(f"  {URL_REPOSITORIO}\n")
        print("O projeto é open source. Sugestões e relatos de bugs são bem-vindos,")
        print("preferencialmente pelo GitHub (issues/discussions).\n")
        from app.core.distribuicao import hash_executavel
        hash_exe = hash_executavel()
        if hash_exe:
            print(f"SHA-256 deste executável: {hash_exe}")
            print("(compare com o SHA256SUMS.txt publicado junto do pacote)\n")
        opcao("[1] Criar atalho na Área de Trabalho")
        opcao("[3] Verificar se há versão nova (uma consulta ao GitHub)")
        opcao("[2] Voltar")
        escolha = ler_escolha()

        if escolha == "3":
            from app.core.distribuicao import verificar_atualizacao
            r = verificar_atualizacao()
            print(f"\n{r['texto']}" + (f"\n{r['url']}" if r.get("nova") else ""))
            pausar()
            continue

        if escolha == "1":
            if not suportado():
                print("\nCriação automática só é suportada no Windows.")
                print(GUIA_MANUAL)
            else:
                try:
                    caminho = criar_atalho_area_trabalho()
                    print(f"\n✅ Atalho criado em: {caminho}")
                except Exception as e:
                    print(f"\n❌ Não foi possível criar automaticamente ({e}).")
                    print(GUIA_MANUAL)
            pausar()
        elif escolha == "2":
            return


def menu_avancado():
    settings = carregar_settings()
    cabecalho("Configurações Avançadas")
    ativas = sum(1 for d in carregar_disciplinas() if d.ativa)
    limite = settings.get("protecao", {}).get("limite_req_por_seg", 0)
    print(f"Carga estimada atual: {estimar_carga(settings['num_workers'], settings['intervalo_busca'], ativas, limite)['texto']}\n")
    print("Perfis prontos de carga (digite a letra no lugar do número de workers):")
    atalhos = {"l": "leve", "m": "moderado", "p": "padrao"}
    for letra, chave in atalhos.items():
        p = PRESETS_CARGA[chave]
        print(f"  [{letra.upper()}] {p['rotulo']}: {p['num_workers']} workers, {p['intervalo_busca']}s — {p['descricao']}")
    print(f"\nWorkers atuais: {settings['num_workers']}")
    novo = input("Novo número de workers (ENTER para manter, ou L/M/P para um perfil): ").strip()
    if novo.lower() in atalhos:
        preset = PRESETS_CARGA[atalhos[novo.lower()]]
        settings["num_workers"] = preset["num_workers"]
        settings["intervalo_busca"] = preset["intervalo_busca"]
        print(f"Perfil {preset['rotulo']} aplicado.")
    else:
        if novo.isdecimal():
            settings["num_workers"] = int(novo)

        print(f"\nIntervalo de busca atual (segundos): {settings['intervalo_busca']}")
        novo = input("Novo intervalo (ENTER para manter): ").strip()
        try:
            if novo:
                settings["intervalo_busca"] = float(novo.replace(",", "."))
        except ValueError:
            pass

    print(f"\nTimeout de requisição atual (segundos): {settings['timeout_req']}")
    novo = input("Novo timeout (ENTER para manter): ").strip()
    if novo.isdecimal():
        settings["timeout_req"] = int(novo)

    problemas = validar_settings(settings)
    if problemas:
        # Antes o terminal salvava qualquer valor (ex: 500 workers) sem conferir.
        print("\nNão salvo — corrija:")
        for p in problemas:
            print(f"  • {p}")
        pausar()
        return
    salvar_settings(settings)
    carga = estimar_carga(settings["num_workers"], settings["intervalo_busca"], ativas, limite)
    print(f"\nSalvo. Carga estimada: {carga['texto']}")
    if carga["alerta"]:
        print(f"⚠️  {carga['alerta']}")
    pausar()


# ── Diagnóstico ──────────────────────────────────────────────────────────

def menu_diagnostico():
    from app.core.diagnostics import checar_conectividade_em_camadas, checar_saude_sistema

    while True:
        cabecalho("Diagnóstico")
        opcao("[1] Diagnóstico completo")
        opcao("[2] Testar conectividade em camadas (Internet → SIGAA → ...)")
        opcao("[3] Ver eventos recentes (Central de Logs em linguagem simples)")
        opcao("[4] Histórico de execuções")
        opcao("[9] Linha do tempo de uma execução")
        opcao("[6] Assistente de solução de problemas e recomendações")
        opcao("[7] Páginas capturadas (dados pessoais mascarados)")
        opcao("[8] Gerar pacote de suporte (.zip sem dados pessoais)")
        opcao("[5] Voltar")
        escolha = ler_escolha()

        if escolha == "1":
            from app.core.seguranca_config import checar_configuracoes_inseguras
            print("\nRodando verificações...\n")
            resultados = [*checar_saude_sistema(), checar_modo_execucao(), *checar_configuracoes_inseguras()]
            try:
                resultados.append(asyncio.run(checar_conectividade_sigaa()))
            except Exception:
                pass
            print(gerar_relatorio_texto(resultados))
            pausar()
        elif escolha == "2":
            print("\nTestando cada camada...\n")
            resultados = asyncio.run(checar_conectividade_em_camadas())
            print(gerar_relatorio_texto(resultados))
            pausar()
        elif escolha == "3":
            menu_eventos()
        elif escolha == "4":
            menu_historico()
        elif escolha == "6":
            menu_assistente()
        elif escolha == "7":
            menu_paginas_capturadas()
        elif escolha == "8":
            menu_pacote_suporte()
        elif escolha == "9":
            menu_linha_do_tempo()
        elif escolha == "5":
            return


def _contexto_ultima_execucao() -> dict:
    """No terminal a execução já terminou quando se chega ao Diagnóstico: usa a última gravada."""
    from app.core.relatorios import listar_relatorios
    lista = listar_relatorios(1)
    return {"snap": None, "ultima": lista[0] if lista else None}


def menu_assistente():
    """Sugestões 079 e 089: sintoma → causa provável e ação; recomendações aplicáveis."""
    from app.core.assistente import SINTOMAS, aplicar_recomendacao, diagnosticar, recomendar_configuracao
    rotulo = {"certa": "CONFIRMADO", "provavel": "PROVÁVEL", "sugestao": "VERIFIQUE"}
    chaves = list(SINTOMAS)
    while True:
        cabecalho("Assistente de solução de problemas")
        for i, chave in enumerate(chaves, start=1):
            opcao(f"[{i}] {SINTOMAS[chave]}")
        opcao("[R] Recomendações de configuração")
        opcao("[V] Voltar")
        escolha = ler_escolha("O que está acontecendo?").lower()
        if escolha == "v":
            return
        settings = carregar_settings()
        if escolha == "r":
            recs = recomendar_configuracao(settings, **_contexto_ultima_execucao())
            if not recs:
                print("\nNenhuma recomendação agora — elas aparecem depois de uma execução com pelo menos 100 buscas.")
            for r in recs:
                print(f"\n💡 {r['texto']}\n   {r['motivo']}")
                if input("   Aplicar? (s/N): ").strip().lower() == "s":
                    problemas = aplicar_recomendacao(settings, r)
                    if problemas:
                        print("   Não aplicado: " + "; ".join(problemas))
                    else:
                        salvar_settings(settings)
                        print("   ✅ Aplicado (vale na próxima execução).")
            pausar()
            continue
        if not (escolha.isdecimal() and 1 <= int(escolha) <= len(chaves)):
            continue
        r = diagnosticar(chaves[int(escolha) - 1], settings, carregar_disciplinas(), obter_sessao().sigaa,
                         **_contexto_ultima_execucao())
        print(f"\n🧭 {r['pergunta']}")
        print(f"(analisado com base em {r['fonte'] or 'nenhuma execução gravada'} e na configuração atual)\n")
        for a in r["achados"]:
            opcao(f"[{rotulo[a['certeza']]}] {a['causa']}")
            if a["evidencia"]:
                print(f"   Evidência: {a['evidencia']}")
            print(f"   O que fazer: {a['acao']}\n")
        pausar()


def menu_paginas_capturadas():
    """Sugestão 064: páginas do SIGAA guardadas para diagnóstico, só como texto e mascaradas."""
    from app.core.suporte import ler_dump, listar_dumps
    while True:
        cabecalho("Páginas capturadas (dados pessoais mascarados)")
        dumps = listar_dumps()[:20]
        if not dumps:
            print("(nenhuma página capturada — bom sinal)")
            pausar()
            return
        for i, d in enumerate(dumps, start=1):
            opcao(f"[{i:>2}] {d['quando'] or '—'}  {d['worker']}  {d['motivo_texto']}  ({d['tamanho_kb']} KB)")
        opcao("[V] Voltar")
        escolha = ler_escolha("Número para ver como texto").lower()
        if escolha == "v" or not escolha:
            return
        if escolha.isdecimal() and 1 <= int(escolha) <= len(dumps):
            lido = ler_dump(dumps[int(escolha) - 1]["nome"], obter_sessao().sigaa)
            if lido:
                cabecalho(lido["motivo_texto"])
                print(lido["texto"][:6000] or "(página sem texto visível)")
                if len(lido["texto"]) > 6000 or lido["cortado"]:
                    print("\n(... página longa: mostrando o começo)")
            pausar()


def menu_pacote_suporte():
    """Sugestão 051: mostra o conteúdo e grava o .zip em data/exportacoes/."""
    from app.core.suporte import conteudo_pacote_suporte, salvar_pacote_suporte
    cabecalho("Pacote de suporte")
    sessao = obter_sessao()
    for a in conteudo_pacote_suporte(sessao.sigaa):
        print(f"• {a['nome']} ({a['tamanho_kb']} KB) — {a['descricao']}")
    print("\nDados pessoais são mascarados; senha, CPF, data de nascimento e tokens nunca entram.")
    if input("Gerar o pacote agora? (s/N): ").strip().lower() == "s":
        print(f"\n✅ Pacote salvo em: {salvar_pacote_suporte(sessao.sigaa)}\nConfira antes de compartilhar.")
    pausar()


def menu_exportar_importar():
    """Sugestão 013: backup da configuração pelo terminal (nunca inclui credenciais)."""
    from datetime import datetime
    from app.core.config import exportar_configuracao, importar_configuracao, pre_visualizar_importacao
    from app.utils.paths import pasta_data
    cabecalho("Exportar / importar configuração")
    opcao("[1] Exportar para data/exportacoes/")
    opcao("[2] Importar de um arquivo")
    opcao("[3] Voltar")
    escolha = ler_escolha()
    if escolha == "1":
        pasta = os.path.join(pasta_data(), "exportacoes")
        os.makedirs(pasta, exist_ok=True)
        destino = os.path.join(pasta, f"sigaa_sniper_config_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
        exportar_configuracao(destino)
        print(f"\n✅ Exportado para: {destino}")
    elif escolha == "2":
        caminho = input("Caminho do arquivo .json exportado pelo programa: ").strip().strip('"')
        try:
            resumo = pre_visualizar_importacao(caminho)
        except Exception as e:
            print(f"\n❌ Arquivo rejeitado: {e}")
            pausar()
            return
        if resumo["problemas_settings"]:
            print("\n❌ O arquivo tem problemas e não será importado:")
            for p in resumo["problemas_settings"]:
                print(f"  • {p}")
        else:
            print(f"\nDisciplinas válidas: {resumo['qtd_disciplinas']} · configurações: {'sim' if resumo['tem_settings'] else 'não'}")
            if input("Aplicar agora? (s/N): ").strip().lower() == "s":
                importar_configuracao(caminho)
                print("✅ Importado (dá para desfazer em Mais opções → Voltar a uma versão anterior).")
    else:
        return
    pausar()


def menu_restaurar_padroes():
    from app.core.config import SECOES_RESTAURAVEIS, restaurar_padroes
    cabecalho("Restaurar configurações padrão")
    print("Nunca mexe em credenciais nem nas disciplinas.\n")
    for i, secao in enumerate(SECOES_RESTAURAVEIS, start=1):
        opcao(f"[{i}] {secao}")
    opcao(f"[{len(SECOES_RESTAURAVEIS) + 1}] TUDO")
    opcao("[V] Voltar")
    escolha = ler_escolha().lower()
    if not escolha.isdecimal() or not 1 <= int(escolha) <= len(SECOES_RESTAURAVEIS) + 1:
        return
    secoes = None if int(escolha) == len(SECOES_RESTAURAVEIS) + 1 else [SECOES_RESTAURAVEIS[int(escolha) - 1]]
    if input(f"Restaurar {'TUDO' if secoes is None else secoes[0]} para o padrão? (s/N): ").strip().lower() == "s":
        salvar_settings(restaurar_padroes(carregar_settings(), secoes))
        print("✅ Restaurado.")
    pausar()


def menu_enderecos():
    """Endereços do SIGAA: os mesmos cinco da Web e da interface gráfica."""
    from app.core.esquema import ROTULOS_URLS
    from app.core.seguranca_config import testar_urls
    while True:
        settings = carregar_settings()
        cabecalho("Endereços do SIGAA")
        print("⚠️  Só altere se souber o que está fazendo: um valor errado impede o programa de funcionar.\n")
        chaves = list(ROTULOS_URLS)
        for i, chave in enumerate(chaves, start=1):
            opcao(f"[{i}] {ROTULOS_URLS[chave]}: {settings['urls'].get(chave, '')}")
        opcao("[T] Testar os endereços (sem login)")
        opcao("[P] Voltar aos endereços oficiais")
        opcao("[V] Voltar")
        escolha = ler_escolha().lower()
        if escolha in ("v", ""):
            return
        if escolha == "t":
            for r in testar_urls(settings["urls"]):
                print(f"  {'✅' if r['ok'] else '❌'} {ROTULOS_URLS.get(r['nome'], r['nome'])}: {r['texto']}")
            pausar()
            continue
        if escolha == "p":
            novas = dict(PADROES_SETTINGS["urls"])
        elif escolha.isdecimal() and 1 <= int(escolha) <= len(chaves):
            valor = input(f"\nNovo endereço de {ROTULOS_URLS[chaves[int(escolha) - 1]]} (ENTER mantém): ").strip()
            if not valor:
                continue
            novas = {**settings["urls"], chaves[int(escolha) - 1]: valor}
        else:
            continue
        settings["urls"] = novas
        problemas = validar_settings(settings)
        if problemas:
            print("\n❌ " + "\n❌ ".join(problemas))
        elif input("Salvar os novos endereços? (s/N): ").strip().lower() == "s":
            salvar_settings(settings)
            print("✅ Salvo.")
        pausar()


def menu_versoes_config():
    """Volta configurações ou disciplinas para uma versão guardada antes de cada alteração."""
    from app.core.config import listar_versoes_config, restaurar_versao_config
    versoes = listar_versoes_config()[:20]
    cabecalho("Versões anteriores")
    print("Cada alteração guarda a versão anterior. Restaurar também guarda a atual, então dá para desfazer.\n")
    if not versoes:
        print("(nenhuma versão guardada ainda)")
        pausar()
        return
    for i, v in enumerate(versoes, start=1):
        opcao(f"[{i:>2}] {v['quando']}  {v['tipo_rotulo']:<14} {v['resumo']}")
    opcao("[V] Voltar")
    escolha = ler_escolha().lower()
    if not escolha.isdecimal() or not 1 <= int(escolha) <= len(versoes):
        return
    v = versoes[int(escolha) - 1]
    if input(f"Voltar {v['tipo_rotulo'].lower()} para {v['quando']}? (s/N): ").strip().lower() == "s":
        try:
            restaurar_versao_config(v["id"])
            print("✅ Restaurado.")
        except ValueError as e:
            print(f"❌ {e}")
    pausar()


def menu_perfis():
    """Sugestão 042: salvar e aplicar cenários (o DRY RUN nunca vem do perfil)."""
    from app.core.config import aplicar_perfil, apagar_perfil, listar_perfis, salvar_perfil
    while True:
        cabecalho("Perfis")
        perfis = listar_perfis()
        if not perfis:
            print("(nenhum perfil ainda — salve a configuração atual com [S])")
        for i, p in enumerate(perfis, start=1):
            opcao(f"[{i}] {p['nome']} — {p['resumo']}")
        opcao("[S] Salvar a configuração atual como perfil")
        opcao("[A] Apagar um perfil")
        opcao("[V] Voltar")
        escolha = ler_escolha("Número para aplicar").lower()
        if escolha in ("v", ""):
            return
        if escolha == "s":
            nome = input("Nome do perfil: ").strip()
            try:
                salvar_perfil(nome, carregar_settings(), carregar_disciplinas())
                print(f"✅ Perfil \"{nome}\" salvo.")
            except ValueError as e:
                print(f"❌ {e}")
            pausar()
        elif escolha == "a":
            numero = input("Número do perfil a apagar: ").strip()
            if numero.isdecimal() and 1 <= int(numero) <= len(perfis):
                apagar_perfil(perfis[int(numero) - 1]["arquivo"])
                print("✅ Perfil apagado.")
                pausar()
        elif escolha.isdecimal() and 1 <= int(escolha) <= len(perfis):
            p = perfis[int(escolha) - 1]
            print(f"\n{p['resumo']}. O DRY RUN continua como está.")
            if input(f"Aplicar \"{p['nome']}\"? (s/N): ").strip().lower() == "s":
                try:
                    novos, disciplinas = aplicar_perfil(p["arquivo"], carregar_settings())
                    salvar_settings(novos)
                    salvar_disciplinas(disciplinas)
                    print("✅ Perfil aplicado.")
                except ValueError as e:
                    print(f"❌ {e}")
                pausar()


def menu_acoes_registradas():
    from app.core import auditoria
    cabecalho("Ações registradas (mais recentes primeiro)")
    acoes = auditoria.listar(40)
    if not acoes:
        print("(nenhuma ação registrada ainda)")
    for a in acoes:
        print(f"{a['quando']}  {a['rotulo']}" + (f" — {a['descricao']}" if a["descricao"] else "") + f"  [{a['origem']}]")
    pausar()


def _horarios_com_mais_vagas(itens) -> None:
    from app.core.regras import descrever_janela
    cabecalho("Horários com mais vagas")
    print("Estatística do seu próprio histórico, não uma garantia: vagas podem surgir em outros horários.\n")
    if not itens:
        print("Nenhuma vaga registrada no período.")
    for i, item in enumerate(itens, start=1):
        print(f"  [{i}] {item['texto']}")
    usaveis = [str(i) for i, item in enumerate(itens, start=1) if item["suficiente"]]
    if not usaveis:
        pausar()
        return
    n = input(f"\nBuscar só num desses horários? Número ({', '.join(usaveis)}; ENTER = não): ").strip()
    if n in usaveis:
        settings = carregar_settings()
        settings["janela"] = itens[int(n) - 1]["sugestao"]
        salvar_settings(settings)
        print(f"✅ Janela diária: {descrever_janela(settings['janela'])}. Fora dela as buscas ficam pausadas.")
        pausar()


def menu_historico():
    """Fase 3 (061/049) no terminal: execuções gravadas, relatório de cada uma e exportação CSV."""
    from datetime import datetime

    from app.core import historico
    from app.core.relatorios import MOTIVOS_FIM, texto_relatorio
    from app.utils.paths import pasta_data

    historico.importar_relatorios_antigos()
    dias, disciplina = None, None

    def exportar(nome, conteudo):
        pasta = os.path.join(pasta_data(), "exportacoes")
        os.makedirs(pasta, exist_ok=True)
        destino = os.path.join(pasta, f"{nome}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv")
        with open(destino, "w", encoding="utf-8", newline="") as f:
            f.write(conteudo)
        print(f"\n✅ Exportado para: {destino}")
        pausar()
    while True:
        cabecalho("Histórico de execuções (últimas 20)")
        if dias or disciplina:
            print(f"Filtro: {disciplina or 'todas as disciplinas'} · {f'últimos {dias} dias' if dias else 'todo o período'}\n")
        execucoes = historico.listar_execucoes(dias, disciplina, limite=20)
        if not execucoes:
            print("(nenhuma execução gravada ainda — cada execução encerrada entra aqui automaticamente)")
        for i, e in enumerate(execucoes, start=1):
            modo = "monitoramento" if e["modo"] == "monitoramento" else ("DRY RUN" if e["dry_run"] else "MATRÍCULA REAL")
            minutos = int((e["duracao_seg"] or 0) // 60)
            opcao(f"[{i:>2}] {datetime.fromtimestamp(e['inicio']).strftime('%d/%m/%Y %H:%M')}  {minutos // 60}h{minutos % 60:02d}m  "
                  f"{modo:<14} {MOTIVOS_FIM.get(e['motivo_fim'], '—'):<46.46} buscas {e['requisicoes']:>6} · vagas {e['vagas_vistas']}")
        opcao("[F] Filtrar por disciplina e período")
        opcao("[G] Gráficos por dia e por horário")
        opcao("[C] Comparar duas execuções")
        opcao("[H] Horários com mais vagas")
        opcao("[E] Exportar execuções em CSV")
        opcao("[L] Exportar vagas vistas em CSV")
        opcao("[A] Ações registradas")
        opcao("[X] Apagar todo o histórico")
        opcao("[V] Voltar")
        escolha = ler_escolha("Número para ver o relatório").lower()
        if escolha == "v":
            return
        if escolha == "a":
            menu_acoes_registradas()
            continue
        if escolha == "e":
            exportar("historico", historico.exportar_execucoes("csv", dias, disciplina))
        elif escolha == "l":
            exportar("vagas", historico.exportar_leituras_vagas("csv", dias, disciplina))
        elif escolha == "f":
            print("Disciplinas no histórico: " + (", ".join(historico.disciplinas_no_historico()) or "nenhuma"))
            disciplina = input("Disciplina (ex: FGA0211-01; ENTER = todas): ").strip().upper() or None
            texto = input("Últimos quantos dias (ENTER = todo o período): ").strip()
            dias = min(int(texto), 3650) or None if texto.isdecimal() else None
        elif escolha == "c":
            numeros = [int(n) for n in re.findall(r"[0-9]+", input("Números das duas execuções (ex: 1 3): "))]
            ids = [execucoes[n - 1]["id"] for n in numeros if 1 <= n <= len(execucoes)]
            print("\n" + historico.texto_comparar(ids))
            pausar()
        elif escolha == "g":
            cabecalho("Gráficos do histórico")
            print(historico.texto_graficos(dias, disciplina))
            pausar()
        elif escolha == "h":
            _horarios_com_mais_vagas(historico.janelas_provaveis(dias or 365, disciplina or ""))
        elif escolha == "x":
            if input("Apagar TODO o histórico? Isso não pode ser desfeito. (s/N): ").strip().lower() == "s":
                historico.apagar_tudo()
                print("✅ Histórico apagado.")
            pausar()
        elif escolha.isdecimal() and 1 <= int(escolha) <= len(execucoes):
            detalhe = historico.obter_execucao(execucoes[int(escolha) - 1]["id"])
            cabecalho("Relatório da execução")
            print(texto_relatorio(detalhe["resumo"]) if detalhe else "Execução não encontrada.")
            pausar()


def _escolher_da_lista(titulo: str, itens: list, atual: int = 0) -> int:
    """Lista numerada; ENTER em branco mantém a escolha atual."""
    for n, item in enumerate(itens, start=1):
        print(f"  [{n}] {item}")
    r = input(f"{titulo} (ENTER mantém): ").strip()
    return int(r) - 1 if r.isdecimal() and 1 <= int(r) <= len(itens) else atual


def menu_linha_do_tempo():
    """A mesma linha do tempo da Web e da janela: só o que conta a história da execução."""
    from app.dashboard.linha_do_tempo import CATEGORIAS_LINHA, PERIODOS, filtrar, linha_do_tempo, tentativas_da_execucao
    from app.terminal.acompanhamento import imprimir_linha_do_tempo
    from app.utils.paths import caminho
    execucao, tipo, periodo, tudo = None, 0, 0, False
    tipos = ["Todos os eventos", *CATEGORIAS_LINHA.values()]
    while True:
        cabecalho("Linha do tempo")
        dados = linha_do_tempo(caminho("data", "sigaa_sniper_audit.json"), execucao)
        itens = filtrar(dados["itens"], ["", *CATEGORIAS_LINHA][tipo], list(PERIODOS.values())[periodo])
        if dados["itens"]:
            mostrados = itens if tudo else itens[-30:]
            print(f"Execução {dados['execucao_id']} — {tipos[tipo]} · {list(PERIODOS)[periodo]} — "
                  f"{len(mostrados)} de {len(itens)} evento(s)\n")
            imprimir_linha_do_tempo(mostrados, tentativas_da_execucao(dados["execucao_id"]))
        else:
            print("Nenhum evento marcante ainda. Inicie uma execução: início, logins, vagas, tentativas e erros aparecem aqui.")
        opcao("[1] Escolher outra execução")
        opcao("[2] Escolher o tipo de evento")
        opcao("[3] Escolher o período")
        opcao("[4] Mostrar só os 30 mais recentes" if tudo else "[4] Mostrar todos")
        opcao("[5] Voltar")
        escolha = ler_escolha()
        if escolha == "1" and dados["execucoes"]:
            execucao = dados["execucoes"][_escolher_da_lista("Execução", dados["execucoes"], dados["execucoes"].index(dados["execucao_id"]))]
        elif escolha == "2":
            tipo = _escolher_da_lista("Tipo", tipos, tipo)
        elif escolha == "3":
            periodo = _escolher_da_lista("Período", list(PERIODOS), periodo)
        elif escolha == "4":
            tudo = not tudo
        elif escolha == "5":
            return


def menu_eventos():
    """Sugestão 016: a mesma tradução para linguagem simples da Central de Logs (GUI/Web)."""
    from app.terminal.acompanhamento import CATEGORIAS, eventos_recentes, imprimir_eventos

    texto, categoria = "", ""
    while True:
        cabecalho("Eventos recentes")
        filtros = []
        if texto:
            filtros.append(f"texto: {texto!r}")
        if categoria:
            filtros.append(f"categoria: {categoria}")
        print(f"Filtros: {', '.join(filtros) or 'nenhum'} — mostrando os 30 mais recentes\n")
        eventos = eventos_recentes(30, texto, categoria)
        if eventos:
            imprimir_eventos(eventos)
        else:
            print("(nenhum evento encontrado — o log fica em data/sigaa_sniper_audit.json)")
        opcao("[1] Filtrar por texto")
        opcao("[2] Filtrar por categoria")
        opcao("[3] Limpar filtros")
        opcao("[4] Atualizar")
        opcao("[5] Voltar")
        escolha = ler_escolha()
        if escolha == "1":
            texto = input("Texto (ex: vaga, timeout, W3): ").strip()
        elif escolha == "2":
            for i, c in enumerate(CATEGORIAS, start=1):
                print(f"  [{i}] {c}")
            n = input("Categoria: ").strip()
            categoria = CATEGORIAS[int(n) - 1] if n.isdecimal() and 1 <= int(n) <= len(CATEGORIAS) else ""
        elif escolha == "3":
            texto, categoria = "", ""
        elif escolha == "5":
            return


def menu_academico_v7():
    """Acesso completo via terminal às funcionalidades acadêmicas e benchmarks,
    compartilhando exatamente os mesmos módulos `app/core/*` da Interface Web e GUI."""
    import asyncio
    from app.core import benchmarks as bench_mod
    from app.core import calendario as cal_mod
    from app.core import catalogo as cat_mod
    from app.core import minha_matricula as mat_mod
    from app.core import operacoes_academicas as ops_mod
    from app.core import planejador as plan_mod
    from app.core.resource_monitor import obter_monitor_recursos
    from app.utils.paths import pasta_data

    try:
        ops_mod.reconciliar_apos_reinicio()
    except Exception:
        pass

    while True:
        cabecalho("Ferramentas Acadêmicas & Benchmarks")
        opcao("[1] 🔎 Catálogo Acadêmico (buscar / atualizar SIGAA / demo / monitorar)")
        opcao("[2] 🎓 Minha Matrícula (ver grade / sincronizar SIGAA / demo / cumpridas)")
        opcao("[3] 🔄 Operações Acadêmicas (Troca / Retirada / Trancamento / Reconciliar)")
        opcao("[4] 🗓️ Planejamento de Matrícula (criar / otimizar / aplicar ao motor)")
        opcao("[5] 📅 Calendário Acadêmico UnB (ver datas BR / SAA / confirmar / .ics)")
        opcao("[6] ⚡ Desempenho em tempo real & Central de Benchmarks (simulado)")
        opcao("[0] Voltar")
        op = ler_escolha()
        if op == "0" or not op:
            return
        if op == "1":
            _sub_catalogo_terminal(cat_mod)
        elif op == "2":
            _sub_matricula_terminal(mat_mod, ops_mod)
        elif op == "3":
            _sub_operacoes_terminal(ops_mod, mat_mod)
        elif op == "4":
            _sub_planejamento_terminal(plan_mod, mat_mod)
        elif op == "5":
            _sub_calendario_terminal(cal_mod, pasta_data)
        elif op == "6":
            _sub_desempenho_terminal(bench_mod, obter_monitor_recursos, pasta_data)


def _sub_catalogo_terminal(cat_mod):
    import asyncio
    while True:
        st = cat_mod.status_catalogo()
        cabecalho("🔎 Catálogo Acadêmico UnB")
        print(f"Cache: {st['total_turmas']} turmas ({st['total_disciplinas']} disc.) · Vigente: {st['semestre_vigente']} · Atualizado: {st['ultima_atualizacao'] or 'nunca'}")
        if st.get("contem_demo"):
            print("⚠️  Contém turmas de DEMONSTRAÇÃO (fictícias).")
        opcao("[1] Pesquisar e adicionar ao monitoramento")
        opcao("[2] Atualizar do SIGAA (Público)")
        opcao("[3] Popular demo offline")
        opcao("[4] Limpar dados demo")
        opcao("[0] Voltar")
        esc = ler_escolha()
        if esc in ("0", ""):
            return
        if esc == "1":
            termo = input("Termo de busca (ENTER = todos): ").strip()
            turno = input("Turno [M/T/N ou ENTER = todos]: ").strip().upper()
            vagas = input("Somente com vagas no cache? [s/N]: ").strip().lower() == "s"
            r = cat_mod.buscar_catalogo(q=termo, turno=turno, apenas_com_vagas=vagas, limite=25)
            print(f"\nEncontradas: {r['total']} (vagas em cache — última atualização: {r['status']['ultima_atualizacao'] or 'nunca'})")
            for idx, t in enumerate(r["itens"], start=1):
                tag = " [DEMO]" if t.get("eh_demo") else ""
                print(f"  [{idx:>2}] {t['codigo']}-{t['turma']} ({t['periodo']}) | {t['nome'][:34]}{tag} | {t['horario']} | vagas: {t['vagas_disponiveis']}/{t['vagas_ofertadas']}")
            sel = input("\nNúmeros para monitorar (ex: 1,2 ou ENTER para pular): ").strip()
            if sel:
                disciplinas = carregar_disciplinas()
                existentes = {d.chave() for d in disciplinas}
                add = 0
                for p in sel.split(","):
                    if p.strip().isdecimal():
                        i = int(p.strip()) - 1
                        if 0 <= i < len(r["itens"]):
                            t = r["itens"][i]
                            ch = f"{t['codigo']}-{t['turma']}"
                            if ch not in existentes and int(t.get("departamento_id") or 0) > 0:
                                disciplinas.append(Disciplina(
                                    codigo=t["codigo"], turma=t["turma"], departamento=int(t["departamento_id"]),
                                    professor=t.get("professor", ""), nome=t.get("nome", ""), horario=t.get("horario", ""),
                                    local=t.get("local", ""), creditos=int(t.get("creditos") or 4), periodo=t.get("periodo", ""),
                                ))
                                existentes.add(ch)
                                add += 1
                if add:
                    salvar_disciplinas(disciplinas)
                print(f"✅ {add} turma(s) adicionada(s) ao monitoramento.")
            pausar()
        elif esc == "2":
            disciplinas = carregar_disciplinas()
            padrao = sorted({d.departamento for d in disciplinas if d.departamento > 0}) or [508, 518, 673]
            raw = input(f"IDs dos departamentos (ENTER = {','.join(map(str, padrao))}): ").strip()
            deptos = [int(x) for x in raw.split(",") if x.strip().isdecimal()] if raw else padrao
            print(f"Atualizando {len(deptos)} departamento(s) do portal público do SIGAA...")
            try:
                res = asyncio.run(cat_mod.atualizar_catalogo_sigaa(deptos))
                print(f"✅ Concluído: {res['turmas_salvas']} turma(s) salva(s), {len(res['erros'])} erro(s).")
            except Exception as e:
                print(f"❌ Erro: {e}")
            pausar()
        elif esc == "3":
            r = cat_mod.popular_catalogo_demo()
            print(f"✅ Catálogo demo populado com {r['turmas_salvas']} turmas.")
            pausar()
        elif esc == "4":
            n = cat_mod.limpar_demo_catalogo()
            print(f"✅ {n} turma(s) demo removida(s).")
            pausar()


def _gravar_exportacao(nome: str, conteudo: str) -> None:
    from app.utils.paths import pasta_data
    pasta = os.path.join(pasta_data(), "exportacoes")
    os.makedirs(pasta, exist_ok=True)
    destino = os.path.join(pasta, nome)
    with open(destino, "w", encoding="utf-8", newline="") as f:
        f.write(conteudo)
    print(f"✅ Exportado para: {destino}")


def _sub_matricula_terminal(mat_mod, ops_mod):
    import asyncio
    while True:
        sessao = obter_sessao()
        conta = mat_mod.hash_conta(sessao.sigaa.usuario)
        vis = mat_mod.visao_consolidada(
            disciplinas_monitoradas=carregar_disciplinas(),
            operacoes_academicas=ops_mod.listar_operacoes(20, conta_hash=conta),
            conta_hash_esperada=conta,
        )
        snap = vis["snapshot"]
        cabecalho("🎓 Minha Matrícula")
        tag_demo = " [DEMO / SIMULADA]" if snap.get("simulada") else ""
        print(f"Semestre: {snap['periodo']} · {len(snap['disciplinas'])} disc. · {snap['carga_horaria_total']}h ({snap['creditos_total']} créd.) · Sinc: {snap['sincronizado_em'] or 'nunca'}{tag_demo}\n")
        for d in snap["disciplinas"]:
            print(f"  [{d['status'].upper()}] {d['codigo']}-{d['turma']} — {d['nome'][:34]} | {d['horario_humano'] or d['horario']} | {d['local']}")
        conflitos = (vis["grade_completa"] or {}).get("conflitos") or []
        if conflitos:
            print("\n⚠️  CONFLITOS:")
            for c in conflitos:
                print(f"  • {c['descricao']}")
        opcao("[1] Sincronizar com SIGAA (real)")
        opcao("[2] Carregar Demo")
        opcao("[3] Limpar Demo")
        opcao("[4] Editar disciplinas cumpridas")
        opcao("[5] Ver grade semanal")
        opcao("[6] Levar as aulas para o calendário (.ics)")
        opcao("[0] Voltar")
        esc = ler_escolha()
        if esc in ("0", ""):
            return
        if esc == "1":
            if not sessao.sigaa.usuario or not sessao.sigaa.senha:
                print("❌ Preencha matrícula e senha em Credenciais antes de sincronizar.")
            else:
                try:
                    r = asyncio.run(mat_mod.sincronizar_com_sigaa(sessao.sigaa, urls=carregar_settings().get("urls")))
                    print(f"✅ Sincronizado: {r['quantidade']} disciplina(s).")
                except Exception as e:
                    print(f"❌ {e}")
            pausar()
        elif esc == "2":
            mat_mod.sincronizar_demo()
            print("✅ Matrícula demo carregada (em arquivo isolado).")
            pausar()
        elif esc == "6":
            from app.core.calendario import exportar_grade_ics
            try:
                _gravar_exportacao("grade_de_aulas.ics", exportar_grade_ics(snap["disciplinas"], snap.get("periodo")))
            except ValueError as e:
                print(f"❌ {e}")
            pausar()
        elif esc == "3":
            mat_mod.limpar_demo()
            print("✅ Matrícula demo limpa.")
            pausar()
        elif esc == "4":
            atuais = ", ".join(snap.get("cumpridas") or [])
            novo = input(f"Códigos cumpridos separados por vírgula [{atuais}]: ").strip()
            if novo:
                s2 = mat_mod.salvar_cumpridas([c.strip() for c in novo.split(",") if c.strip()])
                print(f"✅ {len(s2['cumpridas'])} cumprida(s) salva(s).")
            pausar()
        elif esc == "5":
            print("\nGrade Semanal:")
            for l in (vis["grade_completa"] or {}).get("linhas") or []:
                if l.get("vazio"):
                    continue
                cel = [f"{nm}: " + ",".join(f"{it['codigo']}-{it['turma']}" for it in l["dias"][dk])
                       for dk, nm in (("2", "Seg"), ("3", "Ter"), ("4", "Qua"), ("5", "Qui"), ("6", "Sex"), ("7", "Sáb"))
                       if l["dias"].get(dk)]
                print(f"  {l['rotulo']} ({l['faixa']}) -> " + " | ".join(cel))
            pausar()


def _sub_operacoes_terminal(ops_mod, mat_mod):
    import asyncio
    while True:
        sessao = obter_sessao()
        conta = mat_mod.hash_conta(sessao.sigaa.usuario)
        settings = carregar_settings()
        tranc_ativo = bool((settings.get("academico") or {}).get("habilitar_trancamento_experimental", False))
        ops = ops_mod.listar_operacoes(20, conta_hash=conta)
        cabecalho("🔄 Operações Acadêmicas (Troca / Retirada / Trancamento)")
        if not ops:
            print("(nenhuma operação registrada)\n")
        for i, o in enumerate(ops, start=1):
            alvo = f"{o['codigo_origem']}-{o['turma_origem']} → {o['codigo_destino']}-{o['turma_destino']}" if o["tipo"] == "troca" else f"{o['codigo_origem']}-{o['turma_origem']}"
            print(f"  [{i:>2}] {o['id']} | {o['tipo'].upper():<11} | {alvo:<22} | {'DRY' if o['dry_run'] else 'REAL':<4} | {o['estado_rotulo']}")
        print(f"\nTrancamento experimental: {'ATIVO' if tranc_ativo else 'DESABILITADO'}")
        opcao("[1] Preparar operação")
        opcao("[2] Executar operação")
        opcao("[3] Cancelar")
        opcao("[4] Reconciliar")
        opcao("[5] Alternar trancamento exp.")
        opcao("[0] Voltar")
        esc = ler_escolha()
        if esc in ("0", ""):
            return
        if esc == "1":
            tipo = input("Tipo [troca / retirada / trancamento]: ").strip().lower()
            co = input("Código origem (ex: CIC0090): ").strip().upper()
            to = input("Turma origem (ex: 01): ").strip()
            cd, td = "", ""
            if tipo == "troca":
                cd = input(f"Código destino (ENTER = {co}): ").strip().upper() or co
                td = input("Turma destino (ex: 02): ").strip()
            dry = input("Manter DRY RUN (simulação)? [S/n]: ").strip().lower() != "n"
            try:
                op = ops_mod.preparar_operacao(
                    tipo=tipo, codigo_origem=co, turma_origem=to, codigo_destino=cd, turma_destino=td,
                    dry_run=dry, habilitar_trancamento_experimental=tranc_ativo, conta_hash=conta,
                )
                print(f"✅ Operação {op['id']} preparada (estado: {op['estado_rotulo']}).")
            except ValueError as e:
                print(f"❌ {e}")
            pausar()
        elif esc == "2":
            n = input("Número da operação para executar: ").strip()
            if n.isdecimal() and 1 <= int(n) <= len(ops):
                o = ops[int(n) - 1]
                print("\nRiscos e verificações:")
                for r in o.get("riscos") or []:
                    print(f"  • {r}")
                if input(f"\nConfirmar execução ({'DRY RUN' if o['dry_run'] else 'REAL / IRREVERSÍVEL'})? [s/N]: ").strip().lower() == "s":
                    try:
                        res = asyncio.run(ops_mod.executar_operacao(o["id"], confirmado=True, credenciais=sessao.sigaa, urls=settings.get("urls")))
                        print(f"\n[{res['estado_rotulo']}] {res['mensagem']}")
                    except Exception as e:
                        print(f"❌ {e}")
            pausar()
        elif esc == "3":
            n = input("Número da operação para cancelar: ").strip()
            if n.isdecimal() and 1 <= int(n) <= len(ops):
                try:
                    ops_mod.cancelar_operacao(ops[int(n) - 1]["id"])
                    print("✅ Operação cancelada.")
                except ValueError as e:
                    print(f"❌ {e}")
            pausar()
        elif esc == "4":
            n = input("Número da operação para reconciliar: ").strip()
            if n.isdecimal() and 1 <= int(n) <= len(ops):
                try:
                    res = ops_mod.reconciliar_operacao(ops[int(n) - 1]["id"], conta_hash=conta)
                    print(f"[{res['estado_rotulo']}] {res['mensagem']}")
                except ValueError as e:
                    print(f"❌ {e}")
            pausar()
        elif esc == "5":
            ac = dict(settings.get("academico") or {})
            ac["habilitar_trancamento_experimental"] = not tranc_ativo
            settings["academico"] = ac
            salvar_settings(settings)
            print(f"✅ Trancamento experimental agora está {'ATIVO' if ac['habilitar_trancamento_experimental'] else 'DESABILITADO'}.")
            pausar()


def _itens_do_plano(plan_mod, plano) -> None:
    while True:
        cabecalho(f"Disciplinas de '{plano['nome']}'")
        itens = plano.get("itens") or []
        for i, it in enumerate(itens, start=1):
            turmas = ", ".join([*it["turmas_principais"], *(f"{t} (alternativa)" for t in it["turmas_alternativas"])]) or "todas"
            print(f"  [{i}] {it['codigo']} · turmas: {turmas} · prioridade {it['prioridade']}{' · obrigatória' if it['obrigatoria'] else ''}")
        opcao("[número] Editar")
        opcao("[A] Adicionar")
        opcao("[R] Remover")
        opcao("[V] Voltar")
        escolha = ler_escolha().lower()
        if escolha in ("v", ""):
            return
        if escolha == "r":
            n = input("Número da disciplina: ").strip()
            if not n.isdecimal() or not 1 <= int(n) <= len(itens):
                continue
            itens = [it for i, it in enumerate(itens, start=1) if i != int(n)]
        elif escolha == "a" or (escolha.isdecimal() and 1 <= int(escolha) <= len(itens)):
            item = {} if escolha == "a" else dict(itens[int(escolha) - 1])
            if escolha == "a":
                item["codigo"] = input("Código (ex: CIC0090): ").strip().upper()
                if not item["codigo"]:
                    continue
            turmas = input("Turmas, a principal primeiro (ex: 01,02; '-' = todas; ENTER mantém): ").strip()
            if turmas:
                lista = [] if turmas == "-" else plan_mod.lista_de_texto(turmas)
                item["turmas_principais"], item["turmas_alternativas"] = lista[:1], lista[1:]
            prioridade = input("Prioridade [A]lta, [N]ormal ou [B]aixa (ENTER mantém): ").strip().lower()
            item["prioridade"] = {"a": "alta", "n": "normal", "b": "baixa"}.get(prioridade[:1], item.get("prioridade", "normal"))
            obrigatoria = input("Obrigatória? [s/n, ENTER mantém]: ").strip().lower()
            if obrigatoria in ("s", "n"):
                item["obrigatoria"] = obrigatoria == "s"
            itens = [it for it in itens if it["codigo"] != item["codigo"]] + [item]
        else:
            continue
        plano = plan_mod.salvar_plano({**plano, "itens": itens})


def _preferencias_do_plano(plan_mod, plano) -> None:
    simples = {"carga_max_creditos": "Máximo de créditos", "minimizar_dias": "Menos dias no campus",
               "minimizar_janelas": "Menos tempo vago entre aulas", "respeitar_prerequisitos": "Conferir pré-requisitos"}
    chaves = [*simples, *plan_mod.PREFERENCIAS_EM_LISTA]
    while True:
        cabecalho(f"Preferências de '{plano['nome']}'")
        prefs = {**plan_mod.PREFERENCIAS_PADRAO, **(plano.get("preferencias") or {})}
        for i, chave in enumerate(chaves, start=1):
            valor = prefs[chave]
            texto = ("sim" if valor else "não") if isinstance(valor, bool) else (", ".join(valor) or "nenhum") if isinstance(valor, list) else valor
            opcao(f"[{i}] {simples.get(chave) or plan_mod.PREFERENCIAS_EM_LISTA[chave]}: {texto}")
        opcao("[V] Voltar")
        escolha = ler_escolha().lower()
        if escolha in ("v", ""):
            return
        if not escolha.isdecimal() or not 1 <= int(escolha) <= len(chaves):
            continue
        chave = chaves[int(escolha) - 1]
        if isinstance(prefs[chave], bool):
            prefs[chave] = not prefs[chave]
        else:
            texto = input("Novo valor (separe por vírgula; '-' limpa; ENTER mantém): " if isinstance(prefs[chave], list)
                          else "Máximo de créditos (1 a 60; ENTER mantém): ").strip()
            if not texto or (chave == "carga_max_creditos" and not (texto.isdecimal() and 1 <= int(texto) <= 60)):
                continue
            prefs[chave] = int(texto) if chave == "carga_max_creditos" else [] if texto == "-" else plan_mod.lista_de_texto(texto)
        plano = plan_mod.salvar_plano({**plano, "preferencias": prefs})


def _sub_planejamento_terminal(plan_mod, mat_mod):
    while True:
        planos = plan_mod.carregar_planos()
        cabecalho("🗓️ Planejamento Acadêmico")
        if not planos:
            print("(nenhum plano salvo)\n")
        for i, p in enumerate(planos, start=1):
            print(f"  [{i}] {p['nome']} ({p['periodo']}) — {len(p.get('itens') or [])} disciplina(s)")
        opcao("[1] Criar novo plano")
        opcao("[2] Otimizar plano")
        opcao("[3] Aplicar plano ao monitoramento")
        opcao("[4] Duplicar")
        opcao("[5] Remover")
        opcao("[6] Disciplinas do plano (turmas, prioridade e obrigatória)")
        opcao("[7] Preferências do plano (créditos, professores, horários...)")
        opcao("[8] Exportar plano (JSON)")
        opcao("[9] Importar plano (JSON)")
        opcao("[0] Voltar")
        esc = ler_escolha()
        if esc in ("0", ""):
            return
        if esc in ("6", "7", "8") and planos:
            n = input("Número do plano: ").strip() if len(planos) > 1 else "1"
            if not n.isdecimal() or not 1 <= int(n) <= len(planos):
                continue
            plano = planos[int(n) - 1]
            if esc == "6":
                _itens_do_plano(plan_mod, plano)
            elif esc == "7":
                _preferencias_do_plano(plan_mod, plano)
            else:
                from app.utils.paths import pasta_data
                pasta = os.path.join(pasta_data(), "exportacoes")
                os.makedirs(pasta, exist_ok=True)
                destino = os.path.join(pasta, f"plano_{plano['id']}.json")
                with open(destino, "w", encoding="utf-8") as f:
                    f.write(plan_mod.exportar_plano_json(plano["id"]))
                print(f"✅ Exportado para: {destino}")
                pausar()
            continue
        if esc == "9":
            caminho = input("Caminho do arquivo .json: ").strip().strip('"')
            try:
                with open(caminho, "r", encoding="utf-8") as f:
                    print(f"✅ Plano '{plan_mod.importar_plano_json(f.read())['nome']}' importado.")
            except (OSError, ValueError) as e:
                print(f"❌ Não importado: {e}")
            pausar()
            continue
        if esc == "1":
            nome = input("Nome do plano: ").strip() or "Plano Terminal"
            cods = [c.strip().upper() for c in input("Códigos separados por vírgula (ex: CIC0090, FGA0158): ").split(",") if c.strip()]
            itens = [{"codigo": c, "prioridade": "normal", "obrigatoria": False} for c in cods]
            salvo = plan_mod.salvar_plano({"nome": nome, "itens": itens})
            print(f"✅ Plano '{salvo['nome']}' salvo com {len(salvo['itens'])} disciplina(s).")
            pausar()
        elif esc == "2" and planos:
            n = input("Número do plano: ").strip()
            if n.isdecimal() and 1 <= int(n) <= len(planos):
                snap = mat_mod.carregar_snapshot()
                res = plan_mod.otimizar_plano(planos[int(n) - 1], grade_fixa=snap.get("disciplinas") or (), cumpridas=snap.get("cumpridas") or ())
                est = res["estatisticas"]
                print(f"\nOtimização ({'exata' if est.get('exata') else 'aproximada'}) em {est['tempo_ms']} ms ({est['nos_explorados']} nós):")
                for i, sol in enumerate(res["solucoes"], start=1):
                    m = sol["metricas"]
                    print(f"\nOpção #{i}: {len(sol['escolhidas'])} disc., {sol['creditos_planejados']} créd., {m['dias_campus']} dias, {m['janelas_min']} min janelas")
                    for e in sol["escolhidas"]:
                        print(f"  • {e['codigo']}-{e['turma']} ({e['horario_humano'] or e['horario']}) — {e['professor']}")
            pausar()
        elif esc == "3" and planos:
            n = input("Número do plano para aplicar ao monitoramento: ").strip()
            if n.isdecimal() and 1 <= int(n) <= len(planos):
                snap = mat_mod.carregar_snapshot()
                conv = plan_mod.converter_plano_para_motor(planos[int(n) - 1], matriculadas=snap.get("disciplinas") or ())
                novas = conv["disciplinas"]
                if not novas:
                    print("Nenhuma disciplina nova para adicionar.")
                elif input(f"Adicionar {len(novas)} turma(s) ao monitoramento (sem iniciar execução)? [s/N]: ").strip().lower() == "s":
                    disciplinas = carregar_disciplinas()
                    existentes = {d.chave() for d in disciplinas}
                    add = 0
                    for d in novas:
                        if d.chave() not in existentes:
                            disciplinas.append(d)
                            existentes.add(d.chave())
                            add += 1
                    if add:
                        salvar_disciplinas(disciplinas)
                    print(f"✅ {add} turma(s) adicionada(s).")
            pausar()
        elif esc == "4" and planos:
            n = input("Número do plano para duplicar: ").strip()
            if n.isdecimal() and 1 <= int(n) <= len(planos):
                c = plan_mod.duplicar_plano(planos[int(n) - 1]["id"])
                print(f"✅ Duplicado como '{c['nome']}'.")
            pausar()
        elif esc == "5" and planos:
            n = input("Número do plano para remover: ").strip()
            if n.isdecimal() and 1 <= int(n) <= len(planos):
                plan_mod.remover_plano(planos[int(n) - 1]["id"])
                print("✅ Plano removido.")
            pausar()


def _sub_calendario_terminal(cal_mod, pasta_data):
    while True:
        cal = cal_mod.resumo_calendario()
        cabecalho("📅 Calendário Acadêmico UnB")
        print(f"Vigente: {cal['semestre_vigente']} · Próximo: {cal['proximo_semestre']} · {cal['fuso']}")
        print(f"Última consulta SAA: {cal['ultima_consulta_saa'] or 'ainda não consultada'}\n")
        if cal["janelas_ativas"]:
            print("📌 Em andamento agora:")
            for j in cal["janelas_ativas"]:
                print(f"  • [{j['periodo']}] {j['rotulo']}: {j['intervalo_br']} ({j['procedencia_rotulo']})")
            print()
        print("🗓️ Próximos eventos:")
        for j in cal["proximas_janelas"][:6]:
            print(f"  • [{j['periodo']}] {j['rotulo']}: {j['intervalo_br']} (em {j['dias_restantes']}d · {j['procedencia_rotulo']})")
        opcao("[1] Consultar página da SAA")
        opcao("[2] Confirmar datas do semestre vigente")
        opcao("[3] Exportar .ics")
        opcao("[0] Voltar")
        esc = ler_escolha()
        if esc in ("0", ""):
            return
        if esc == "1":
            try:
                r = cal_mod.atualizar_calendario_saa()
                print(f"✅ SAA consultada: {r['documentos']} documento(s), {len(r['mudancas'])} mudança(s).")
            except Exception as e:
                print(f"❌ {e}")
            pausar()
        elif esc == "2":
            cal_mod.confirmar_revisao_calendario(cal["semestre_vigente"])
            print(f"✅ Datas de {cal['semestre_vigente']} confirmadas manualmente.")
            pausar()
        elif esc == "3":
            _gravar_exportacao("calendario_unb.ics", cal_mod.exportar_ics())
            pausar()


def _sub_desempenho_terminal(bench_mod, obter_monitor_recursos, pasta_data):
    while True:
        rec = obter_monitor_recursos().amostrar_pronto()
        app_m, sys_m, arm = ({k: "—" if v is None else v for k, v in rec[g].items()} for g in ("app", "sistema", "armazenamento"))
        def cpu(valor):
            return "medindo" if valor == "—" else f"{valor}%"
        cabecalho("⚡ Desempenho & Benchmarks (100% Simulado)")
        print(f"SIGAA Sniper (PID {rec['pid']}): RAM={app_m['ram_atual_mb']} MB (pico={app_m['ram_pico_mb']} MB) | CPU={cpu(app_m['cpu_atual_pct'])} | Threads={app_m['threads']}")
        if rec["sistema"].get("ram"):
            print(f"Computador: RAM={sys_m['ram']['usada_mb']}/{sys_m['ram']['total_mb']} MB ({sys_m['ram']['percentual']}%) | CPU={cpu(sys_m['cpu_total_pct'])}")
        print(f"Armazenamento: Hist={arm['historico_mb']} MB | Cat={arm['catalogo_mb']} MB | Bench={arm['benchmarks_mb']} MB | Logs={arm['logs_mb']} MB")
        opcao("[1] Benchmark Rápido")
        opcao("[2] Benchmark Padrão")
        opcao("[3] Comparar último c/ v6.2.0")
        opcao("[4] Exportar último CSV")
        opcao("[5] Benchmark mais longo (completo, estabilidade ou longa duração)")
        opcao("[6] Apagar os resultados guardados")
        opcao("[0] Voltar")
        esc = ler_escolha()
        if esc in ("0", ""):
            return
        if esc == "6":
            if input("Apagar todos os benchmarks guardados? (s/N): ").strip().lower() == "s":
                print(f"✅ {bench_mod.apagar_benchmarks()} resultado(s) apagado(s).")
            pausar()
            continue
        if esc == "5":
            esc = {"c": "completo", "e": "estabilidade", "l": "longa_duracao"}.get(
                input("[C] Completo, [E] Estabilidade ou [L] Longa duração (ENTER cancela): ").strip().lower(), "")
            if not esc:
                continue
        if esc in ("1", "2", "completo", "estabilidade", "longa_duracao"):
            perfil = {"1": "rapido", "2": "padrao"}.get(esc, esc)
            print(f"Executando benchmark '{perfil}' contra SIGAA simulado...")
            res = bench_mod.executar_benchmark(perfil=perfil)
            print(f"\n✅ {res['id']} concluído em {res['duracao_seg']}s ({res['status']}):")
            for _k, v in res["resultados"].items():
                print(f"  • {v['rotulo']}: {'OK' if v.get('ok') else 'FALHA'} — {v.get('resumo') or v.get('erro')}")
            pausar()
        elif esc == "3":
            hist = bench_mod.listar_benchmarks(limite=1)
            if not hist:
                print("Execute um benchmark primeiro.")
            else:
                comp = bench_mod.comparar_benchmarks("baseline-v6.2.0", hist[0]["id"])
                print("\n".join(f"  {linha}" for linha in bench_mod.texto_comparacao(comp)))
            pausar()
        elif esc == "4":
            hist = bench_mod.listar_benchmarks(limite=1)
            if not hist:
                print("Nenhum benchmark salvo.")
            else:
                pasta = os.path.join(pasta_data(), "exportacoes")
                os.makedirs(pasta, exist_ok=True)
                dados, _mime, nome = bench_mod.exportar_benchmarks("csv", hist[0]["id"])
                destino = os.path.join(pasta, nome)
                with open(destino, "wb") as f:
                    f.write(dados)
                print(f"✅ Exportado para: {destino}")
            pausar()


if __name__ == "__main__":
    menu_principal()
