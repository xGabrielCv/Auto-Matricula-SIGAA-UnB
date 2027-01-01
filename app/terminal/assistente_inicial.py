"""
Configuração inicial no terminal, só com o teclado: as mesmas etapas, a mesma validação e o mesmo
resumo da Web e da interface gráfica (app/core/configuracao_inicial.py). Nada é salvo antes de concluir.
"""
from __future__ import annotations

import getpass

from app.core import configuracao_inicial as ci
from app.core.config import carregar_disciplinas, carregar_settings
from app.core.credentials import obter_sessao
from app.terminal import menu
from app.terminal.teclado import ler_escolha, opcao


def _sim(valor) -> str:
    return "sim" if valor else "não"


def _problemas(r) -> bool:
    """Mostra problemas e avisos; True quando há algo a corrigir."""
    for p in r["problemas"]:
        print(f"❌ {p}")
    for a in r["avisos"]:
        print(f"ℹ️  {a}")
    if r["problemas"] or r["avisos"]:
        menu.pausar()
    return bool(r["problemas"])


def _itens_credenciais(d, _existentes):
    c = d["credenciais"]

    def texto(chave, rotulo):
        return lambda: c.update({chave: input(f"{rotulo}: ").strip()})
    print("Ficam só na memória desta execução. Pode deixar em branco e preencher depois.\n")
    return [(f"Matrícula: {c['usuario'] or '—'}", texto("usuario", "Matrícula (usuário do SIGAA)")),
            (f"Senha: {'preenchida' if c['senha'] else '—'}", lambda: c.update(senha=getpass.getpass("Senha (não aparece na tela): "))),
            (f"CPF: {'preenchido' if c['cpf'] else '—'}", texto("cpf", "CPF (ex: 123.456.789-09)")),
            (f"Data de nascimento: {c['nascimento'] or '—'}", texto("nascimento", "Data de nascimento (DD/MM/AAAA)"))]


def _itens_disciplinas(d, existentes):
    print(f"{len(existentes)} já cadastrada(s). Adicione quantas quiser, ou nenhuma agora.\n")

    def adicionar():
        nova = {"codigo": input("Código da disciplina (ex: FGA0211): ").strip().upper(), "turma": input("Turma (ex: 01): ").strip()}
        nova["departamento"] = str(menu.pedir_departamento() or "")
        nova["grupo"], nova["prioridade"] = menu._pedir_grupo_e_prioridade()
        if not _problemas(ci.validar_etapa("disciplina", nova, existentes + [ci.disciplina_de_dados(x)[0] for x in d["disciplinas"]])):
            d["disciplinas"].append(nova)
    return [("Adicionar uma disciplina", adicionar),
            *((f"Tirar {x['codigo']}-{x['turma']} da lista", lambda x=x: d["disciplinas"].remove(x)) for x in d["disciplinas"])]


def _itens_execucao(d, _existentes):
    e = d["execucao"]
    perfis = ci.perfis(carregar_settings())

    def alternar(chave):
        return lambda: e.update({chave: not e[chave]})

    def proximo_perfil():
        chaves = list(perfis)
        e["preset"] = chaves[(chaves.index(e["preset"]) + 1) % len(chaves)]
    matricula = e["modo"] == "matricula"
    if matricula and not e["dry_run"]:
        print("⚠️  Sem DRY RUN, ao achar vaga o programa confirma a matrícula de verdade.\n")
    p = perfis[e["preset"]]
    return [(f"Modo: {'Matrícula automática' if matricula else 'Somente monitoramento (avisa, nunca matricula sozinho)'}",
             lambda: e.update(modo="monitoramento" if matricula else "matricula")),
            *([(f"DRY RUN (simula tudo, sem confirmar a matrícula): {_sim(e['dry_run'])}", alternar("dry_run"))] if matricula else []),
            (f"Perfil de carga: {p['rotulo']} ({p['num_workers']} workers, {p['intervalo_busca']:g} s)", proximo_perfil),
            (f"Verificar login e disciplinas antes de começar: {_sim(e['verificacao_previa'])}", alternar("verificacao_previa"))]


def _itens_notificacoes(d, _existentes):
    n = d["notificacoes"]
    print("O programa funciona sem nenhuma. Telegram, ntfy e alarme ficam em Configurações → Notificações.\n")

    def webhook():
        n["webhook_ativo"] = not n["webhook_ativo"]
        if n["webhook_ativo"]:
            n["webhook_formato"], n["webhook_url"] = menu.pedir_webhook(n["webhook_url"])

    def email():
        n["email_ativo"] = not n["email_ativo"]
        if n["email_ativo"]:
            n["email"], n["email_senha"] = menu.pedir_email(n["email"], n["email_senha"])
    itens = [(f"Aviso na área de notificações do Windows: {_sim(n['windows_ativo'])}", lambda: n.update(windows_ativo=not n["windows_ativo"])),
             (f"Webhook (Discord, Slack...): {_sim(n['webhook_ativo'])}", webhook),
             (f"E-mail: {_sim(n['email_ativo'])}", email)]
    if n["webhook_ativo"] or n["email_ativo"]:
        itens.append((f"Guardar a URL e a senha neste computador: {_sim(n['lembrar_segredos'])}",
                      lambda: n.update(lembrar_segredos=not n["lembrar_segredos"])))
    return itens


def _itens_paineis(d, _existentes):
    p = d["paineis"]
    return [(f"{rotulo}: {_sim(p[chave])}", lambda chave=chave: p.update({chave: not p[chave]})) for chave, rotulo in (
        ("carregar_ultima_execucao", "Mostrar os dados da última execução ao abrir"),
        ("abrir_dashboard_ao_iniciar", "Ir para o Dashboard ao iniciar uma execução"))]


_ITENS = {"credenciais": _itens_credenciais, "disciplinas": _itens_disciplinas, "execucao": _itens_execucao,
          "notificacoes": _itens_notificacoes, "paineis": _itens_paineis}


def configuracao_inicial() -> None:
    settings, existentes, sessao = carregar_settings(), carregar_disciplinas(), obter_sessao()
    dados = ci.dados_iniciais(settings, existentes, sessao)
    etapa = 0
    while True:
        chave, nome = ci.ETAPAS[etapa]
        menu.cabecalho(f"Configuração inicial · etapa {etapa + 1} de {len(ci.ETAPAS)}: {nome}")
        if chave == "boas_vindas":
            print("O essencial em etapas curtas. Nada é salvo até você revisar e concluir.\n")
        elif chave == "revisao":
            print("\n".join(ci.resumo(dados, settings)) + "\n")
        itens = _ITENS[chave](dados, existentes) if chave in _ITENS else []
        opcao("[P] Concluir e salvar" if chave == "revisao" else "[P] Próxima etapa")
        for i, (rotulo, _acao) in enumerate(itens, start=1):
            opcao(f"[{i}] {rotulo}")
        if etapa:
            opcao("[D] Configurar depois (fecha sem salvar)")
            opcao("[V] Voltar à etapa anterior")
        else:
            opcao("[D] Sair e configurar depois")
        escolha = ler_escolha(inicial="p").lower()
        if escolha == "d":
            ci.dispensar(settings)
            return
        if escolha == "v":
            etapa = max(0, etapa - 1)
        elif escolha.isdecimal() and 1 <= int(escolha) <= len(itens):
            itens[int(escolha) - 1][1]()
        elif escolha == "p" and chave == "revisao":
            problemas = ci.aplicar(dados, settings, existentes, sessao)[2]
            if not _problemas({"problemas": problemas, "avisos": []}):
                print("✅ Configuração salva. Você pode mudar tudo depois em Configurações.")
                menu.pausar()
                return
        elif escolha == "p" and not (chave in ("credenciais", "execucao", "notificacoes")
                                     and _problemas(ci.validar_etapa(chave, dados[chave], existentes))):
            etapa += 1
