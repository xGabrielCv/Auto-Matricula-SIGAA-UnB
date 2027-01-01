"""
Esquema único dos campos numéricos da configuração (Fase 7 — sugestão 044).

Antes, cada faixa estava escrita em até quatro lugares — validação, Spinbox da
interface gráfica, <input> da Web e terminal — e já tinha divergido (o tamanho
do log aceitava 1–1000 na validação e 1–500 na tela; o JSON de auditoria nem
era validado). Agora a faixa de cada campo mora aqui: `validar_settings` usa
este esquema, a interface gráfica pede a faixa com `faixa()` e a Web recebe o
esquema junto das configurações avançadas.
"""
from __future__ import annotations

import copy
import re
from typing import Any, Dict, List, NamedTuple, Optional, Tuple


class Campo(NamedTuple):
    rotulo: str
    minimo: float
    maximo: float
    inteiro: bool = True
    unidade: str = ""
    padrao_ausente: Optional[float] = None  # valor assumido se a chave não existir (configs antigas)


ESQUEMA: Dict[str, Campo] = {
    "num_workers": Campo("Número de workers", 1, 100),
    "intervalo_busca": Campo("Intervalo de busca", 0.05, 60, inteiro=False, unidade=" segundos"),
    "timeout_req": Campo("Timeout de requisição", 1, 120, unidade=" segundos"),
    "logs.tamanho_max_mb": Campo("Tamanho máximo dos dumps de debug", 1, 500, unidade=" MB"),
    "logs.arquivos_mantidos": Campo("Dumps de debug mantidos", 0, 50, padrao_ausente=5),
    "json_audit.tamanho_max_mb": Campo("Tamanho máximo do log principal", 1, 500, unidade=" MB", padrao_ausente=20),
    "json_audit.arquivos_mantidos": Campo("Arquivos antigos do log principal", 0, 50, padrao_ausente=3),
    "historico.dias_retencao": Campo("Retenção do histórico", 0, 3650, unidade=" dias (0 = guardar sempre)", padrao_ausente=180),
    "protecao.limite_req_por_seg": Campo("Limite de buscas por segundo", 0, 200, inteiro=False, unidade=" (0 = sem limite)", padrao_ausente=20),
    "protecao.logins_simultaneos": Campo("Logins simultâneos", 1, 20, padrao_ausente=3),
    "web.porta": Campo("Porta da Interface Web", 1024, 65535, padrao_ausente=8765),
    "web.expirar_inatividade_min": Campo("Expiração da Interface Web", 0, 720, unidade=" minutos (0 = nunca)", padrao_ausente=0),
    "alertas.taxa_erro_pct": Campo("Limite da taxa de erro (%)", 5, 100, padrao_ausente=30),
    "alertas.taxa_erro_min": Campo("Minutos da taxa de erro", 1, 60, padrao_ausente=2),
    "alertas.sem_resposta_min": Campo("Minutos sem resposta do SIGAA", 1, 120, padrao_ausente=5),
    "alertas.sem_busca_min": Campo("Minutos sem nenhuma busca", 1, 120, padrao_ausente=2),
    "interface.escala_fonte": Campo("Tamanho da fonte da interface gráfica (%)", 80, 160, padrao_ausente=100),
    "limite_matriculas": Campo("Parar depois de quantas matrículas", 0, 20, unidade=" (0 = sem limite)", padrao_ausente=0),
    "abertura.contagem_seg": Campo("Contagem antes de abrir sozinho", 0, 60, unidade=" segundos", padrao_ausente=5),
    "notificacoes.vaga_repetir_min": Campo("Repetir o aviso de vaga aberta", 0, 1440, unidade=" minutos (0 = só quando abrir ou aumentar)",
                                           padrao_ausente=5),
    "notificacoes.alarme.repeticoes": Campo("Repetições do alarme", 1, 20, padrao_ausente=3),
    "notificacoes.alarme.duracao_seg": Campo("Duração do alarme", 1, 120, unidade=" segundos", padrao_ausente=20),
    "notificacoes.resumo_intervalo_horas": Campo("Intervalo do resumo periódico", 0.5, 48, inteiro=False, unidade=" horas", padrao_ausente=6),
}


def faixa(chave: str) -> Tuple[float, float]:
    campo = ESQUEMA[chave]
    return campo.minimo, campo.maximo


def _obter(settings: Dict[str, Any], chave: str, padrao: Any) -> Any:
    atual: Any = settings
    for parte in chave.split("."):
        if not isinstance(atual, dict) or parte not in atual:
            return padrao
        atual = atual[parte]
    return atual


def _numero(valor: float) -> str:
    return str(int(valor)) if float(valor).is_integer() else str(valor).replace(".", ",")


def problemas_numericos(settings: Dict[str, Any]) -> List[str]:
    problemas = []
    for chave, campo in ESQUEMA.items():
        valor = _obter(settings, chave, campo.padrao_ausente if campo.padrao_ausente is not None else 0)
        tipo_ok = isinstance(valor, int) if campo.inteiro else isinstance(valor, (int, float))
        if not tipo_ok or isinstance(valor, bool) or not campo.minimo <= valor <= campo.maximo:
            problemas.append(f"{campo.rotulo} deve estar entre {_numero(campo.minimo)} e {_numero(campo.maximo)}{campo.unidade}.")
    return problemas


# ── Opções descritas uma vez e desenhadas pelas três interfaces (8.0) ─────
#
# Web, interface gráfica e terminal percorrem esta lista para montar os campos, ler e
# gravar. Uma opção nova entra aqui (e em PADROES_SETTINGS) e aparece nas três.

RE_HORA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class Opcao(NamedTuple):
    chave: str
    rotulo: str
    tipo: str  # "bool" | "inteiro" | "numero" | "escolha" | "hora" | "texto"
    secao: str
    ajuda: str = ""
    escolhas: Tuple[Tuple[str, str], ...] = ()
    # Já tem campo próprio na Web; aparece só onde a lista é pedida com `todas` (terminal e alguns blocos da janela).
    so_terminal: bool = False


SECOES_OPCOES: Dict[str, str] = {
    "execucao": "Durante a execução", "protecao": "Ritmo das buscas", "abertura": "Ao abrir o programa",
    "avisos": "Quando avisar", "telegram": "Comandos pelo Telegram", "alarme": "Alarme sonoro",
    "alertas": "Alertas de problema", "historico": "Histórico e painéis", "aparencia": "Aparência",
    "web": "Interface Web", "registros": "Arquivos de log", "atualizacoes": "Versão nova",
}

OPCOES: List[Opcao] = [
    Opcao("limite_matriculas", "Parar depois de quantas matrículas", "inteiro", "execucao",
          "0 continua até acabar a lista. Com 1, a execução termina assim que a primeira turma for garantida."),
    Opcao("manter_acordado", "Não deixar o computador suspender durante a execução", "bool", "execucao",
          "A tela pode apagar normalmente; só a suspensão fica adiada até a execução terminar (Windows)."),
    Opcao("protecao.ritmo_adaptativo", "Diminuir o ritmo sozinho quando o SIGAA ficar lento", "bool", "protecao",
          "O intervalo entre buscas cresce até 4 vezes enquanto as respostas demorarem mais que o normal e volta aos poucos."),
    Opcao("abertura.modo", "O que abrir", "escolha", "abertura",
          "Vale ao abrir o SIGAA-Sniper.exe ou o run.bat. Uma tecla durante a contagem leva ao menu.",
          (("web", "Interface Web"), ("gui", "Interface gráfica"), ("menu", "Menu do terminal"))),
    Opcao("abertura.contagem_seg", "Segundos de contagem antes de abrir", "inteiro", "abertura"),
    Opcao("notificacoes.vaga_repetir_min", "Repetir o aviso de uma vaga que continua aberta (minutos)", "inteiro", "avisos",
          "0 avisa só quando a vaga abre ou aumenta."),
    Opcao("notificacoes.incluir_link", "Incluir o link do SIGAA nos avisos de vaga", "bool", "avisos"),
    Opcao("notificacoes.silencio.ativo", "Horário silencioso", "bool", "avisos",
          "Nesse horário só passam os avisos de matrícula e de parada da execução."),
    Opcao("notificacoes.silencio.inicio", "Silêncio começa às", "hora", "avisos"),
    Opcao("notificacoes.silencio.fim", "Silêncio termina às", "hora", "avisos"),
    Opcao("notificacoes.telegram_comandos", "Aceitar comandos do meu chat durante a execução", "bool", "telegram",
          "/status, /vagas, /pausar, /retomar e /parar. Só o chat ID configurado é obedecido, e nenhum comando inicia "
          "matrícula nem desliga o modo de teste."),
    *(Opcao(chave, rotulo, tipo, secao, "", escolhas, so_terminal=True) for chave, rotulo, tipo, secao, escolhas in (
        ("protecao.limite_req_por_seg", "Teto de buscas por segundo (0 = sem teto)", "numero", "protecao", ()),
        ("protecao.logins_simultaneos", "Logins simultâneos", "inteiro", "protecao", ()),
        ("protecao.disjuntor", "Pausar as buscas quando o SIGAA ficar instável", "bool", "protecao", ()),
        ("notificacoes.alarme_ativo", "Tocar um alarme ao encontrar vaga", "bool", "alarme", ()),
        ("notificacoes.alarme.repeticoes", "Repetições", "inteiro", "alarme", ()),
        ("notificacoes.alarme.duracao_seg", "Duração máxima (segundos)", "inteiro", "alarme", ()),
        ("alertas.ativo", "Avisar quando algo parecer errado", "bool", "alertas", ()),
        ("alertas.taxa_erro_pct", "Taxa de erro acima de (%)", "inteiro", "alertas", ()),
        ("alertas.taxa_erro_min", "...sustentada por (minutos)", "inteiro", "alertas", ()),
        ("alertas.sem_resposta_min", "SIGAA sem responder por (minutos)", "inteiro", "alertas", ()),
        ("alertas.sem_busca_min", "Nenhuma busca por (minutos)", "inteiro", "alertas", ()),
        ("historico.ativo", "Gravar cada execução no histórico", "bool", "historico", ()),
        ("historico.dias_retencao", "Guardar por quantos dias (0 = sempre)", "inteiro", "historico", ()),
        ("abrir_dashboard_ao_iniciar", "Ir para o Dashboard ao iniciar uma execução", "bool", "historico", ()),
        ("carregar_ultima_execucao", "Mostrar os dados da última execução ao abrir", "bool", "historico", ()),
        ("interface.tema", "Tema da interface gráfica", "escolha", "aparencia",
         (("claro", "Claro"), ("escuro", "Escuro"), ("sistema", "Igual ao do Windows"))),
        ("interface.escala_fonte", "Tamanho da fonte da interface gráfica (%)", "inteiro", "aparencia", ()),
        ("web.modo_aplicativo", "Interface Web numa janela própria", "bool", "web", ()),
        ("web.abrir_navegador", "Abrir o navegador sozinho", "bool", "web", ()),
        ("web.porta", "Porta", "inteiro", "web", ()),
        ("web.host", "Endereço (127.0.0.1 = só este computador)", "texto", "web", ()),
        ("web.expirar_inatividade_min", "Encerrar a sessão após minutos sem uso (0 = nunca)", "inteiro", "web", ()),
        ("json_audit.tamanho_max_mb", "Tamanho máximo do log principal (MB)", "inteiro", "registros", ()),
        ("json_audit.arquivos_mantidos", "Arquivos antigos do log principal mantidos", "inteiro", "registros", ()),
        ("logs.arquivos_mantidos", "Páginas de erro capturadas mantidas", "inteiro", "registros", ()),
        ("debug.nivel_log_console", "Detalhe das mensagens no terminal", "escolha", "registros",
         (("INFO", "Normal"), ("DEBUG", "Detalhado"))),
        ("atualizacoes.verificar_ao_abrir", "Verificar se há versão nova ao abrir", "bool", "atualizacoes", ()),
    )),
]


ROTULOS_URLS: Dict[str, str] = {
    "cas_login": "Login (CAS)", "portal_discente": "Portal do discente", "matricula_extra": "Matrícula extraordinária",
    "confirmacao": "Confirmação", "sigaa_base": "Base do SIGAA",
}


def opcoes_da_secao(*secoes: str, todas: bool = False) -> List[Opcao]:
    return [o for o in OPCOES if o.secao in secoes and (todas or not o.so_terminal)]


def valor_opcao(settings: Dict[str, Any], chave: str) -> Any:
    from app.core.config import PADROES_SETTINGS
    return _obter(settings, chave, _obter(PADROES_SETTINGS, chave, None))


def texto_opcao(opcao: Opcao, valor: Any) -> str:
    if opcao.tipo == "bool":
        return "sim" if valor else "não"
    return dict(opcao.escolhas).get(valor, str(valor))


def aplicar_opcoes(settings: Dict[str, Any], valores: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """Cópia de `settings` com os valores aplicados e a lista de problemas (vazia = tudo certo).
    Só entram chaves conhecidas; o resto é ignorado."""
    novos, problemas = copy.deepcopy(settings), []
    for o in OPCOES:
        if o.chave not in (valores or {}):
            continue
        valor = valores[o.chave]
        if o.tipo == "bool":
            valor = valor if isinstance(valor, bool) else str(valor).strip().lower() in ("1", "true", "sim", "s", "on")
        elif o.tipo in ("inteiro", "numero"):
            campo = ESQUEMA[o.chave]
            try:
                valor = int(str(valor).strip()) if o.tipo == "inteiro" else float(str(valor).strip().replace(",", "."))
            except ValueError:
                valor = None
            if valor is None or not campo.minimo <= valor <= campo.maximo:
                problemas.append(f"{o.rotulo}: use um número de {_numero(campo.minimo)} a {_numero(campo.maximo)}.")
                continue
        elif o.tipo == "hora":
            valor = str(valor).strip()[:5]
            if not RE_HORA.match(valor):
                problemas.append(f"{o.rotulo}: use HH:MM, por exemplo 23:00.")
                continue
        elif o.tipo == "texto":
            valor = str(valor).strip()[:200]
            if not valor:
                problemas.append(f"{o.rotulo}: não pode ficar vazio.")
                continue
        elif valor not in dict(o.escolhas):
            problemas.append(f"{o.rotulo}: escolha uma das opções da lista.")
            continue
        *pais, folha = o.chave.split(".")
        alvo = novos
        for p in pais:
            alvo = alvo.setdefault(p, {})
        alvo[folha] = valor
    return novos, problemas


def problemas_opcoes(settings: Dict[str, Any]) -> List[str]:
    _novos, problemas = aplicar_opcoes({}, {o.chave: valor_opcao(settings, o.chave) for o in OPCOES if o.tipo in ("hora", "escolha")})
    return problemas


def opcoes_para_web(settings: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [{**o._asdict(), "escolhas": [list(e) for e in o.escolhas], "valor": valor_opcao(settings, o.chave),
             **({"min": ESQUEMA[o.chave].minimo, "max": ESQUEMA[o.chave].maximo} if o.tipo == "inteiro" else {})}
            for o in OPCOES if not o.so_terminal]


def esquema_para_web() -> Dict[str, Dict[str, Any]]:
    return {chave: {"min": c.minimo, "max": c.maximo, "inteiro": c.inteiro} for chave, c in ESQUEMA.items()}
