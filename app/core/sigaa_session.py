"""
Camada HTTPX reutilizável de sessões do SIGAA UnB (SIGAA Sniper 7.0.0).

Centraliza utilitários de comunicação HTTP/JSF (pública e autenticada) sem
substituir nem quebrar o caminho quente do `SigaaWorker` em `app/core/engine.py`.

Usada por:
  - Catálogo acadêmico público (`app/core/catalogo.py`) — sem login;
  - Minha Matrícula (`app/core/minha_matricula.py`) — leitura autenticada;
  - Operações acadêmicas (`app/core/operacoes_academicas.py`) — retirada/troca/trancamento.

Incorpora otimizações validadas no `2026-2-Followw` e `VagasUnB-Extraordinaria`:
  - Cache de `SSLContext` compartilhado (evita recarregar certificados do SO);
  - Warm-up obrigatório em `/sigaa/public/home.jsf` na sessão pública (evita
    descarte silencioso de POST pelo JSF);
  - Helpers de extração de `javax.faces.ViewState`, `jscook_action` e submit JSF.
"""
from __future__ import annotations

import functools
import re
import ssl
from typing import Any, Dict, NamedTuple, Optional, Tuple
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from app.core.credentials import CredenciaisSigaa

URL_SIGAA_BASE = "https://sigaa.unb.br"
URL_PUBLIC_HOME = "https://sigaa.unb.br/sigaa/public/home.jsf"
URL_PUBLIC_TURMAS = "https://sigaa.unb.br/sigaa/public/turmas/listar.jsf"
URL_CAS_LOGIN = "https://autenticacao.unb.br/sso-server/login?service=https%3A%2F%2Fsig.unb.br%2Fsigaa%2Flogin%2Fcas"
URL_PORTAL_DISCENTE = "https://sigaa.unb.br/sigaa/portais/discente/discente.jsf"
URL_TURMAS_DISCENTE = "https://sigaa.unb.br/sigaa/portais/discente/turmas.jsf"

HEADERS_NAVEGADOR = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8",
    "Connection": "keep-alive",
}

RE_VIEWSTATE = re.compile(r'name=["\']javax\.faces\.ViewState["\'][^>]*value=["\']([^"\']+)["\']')
RE_ID_DISCENTE = re.compile(r'name=["\']id["\']\s+value=["\'](\d+)["\']')


@functools.lru_cache(maxsize=1)
def ssl_context_compartilhado() -> ssl.SSLContext:
    """SSLContext padrão reutilizado entre clientes HTTPX (economia de CPU/RAM na criação)."""
    return ssl.create_default_context()


def extrair_viewstate(html: str) -> Optional[str]:
    m = RE_VIEWSTATE.search(html or "")
    if m:
        return m.group(1)
    soup = BeautifulSoup(html or "", "html.parser")
    inp = soup.find("input", attrs={"name": "javax.faces.ViewState"})
    if inp:
        return inp.get("value")
    return None


def montar_submit_jsf(
    html: str,
    form_id: str,
    sobrepor: Optional[Dict[str, str]] = None,
    texto_botao: Optional[str] = None,
) -> Optional[Tuple[str, Dict[str, str]]]:
    """Lê todos os inputs/selects de um formulário JSF, sobrepõe `sobrepor`,
    localiza o botão submit pelo `value` (ou primeiro submit) e devolve `(action, payload)`."""
    soup = BeautifulSoup(html or "", "html.parser")
    form = soup.find("form", id=form_id) or soup.find("form", attrs={"name": form_id})
    if form is None:
        return None
    action = str(form.get("action") or "")
    payload: Dict[str, str] = {}
    botao_escolhido: Optional[Tuple[str, str]] = None

    for inp in form.find_all(["input", "select", "textarea"]):
        nome = inp.get("name")
        if not nome:
            continue
        tag = inp.name.lower()
        tipo = (inp.get("type") or "").lower()
        if tag == "select":
            opt = inp.find("option", selected=True) or inp.find("option")
            payload[nome] = str(opt.get("value", "")) if opt else ""
        elif tipo in ("submit", "image"):
            val = str(inp.get("value") or "")
            if texto_botao and texto_botao.lower() in val.lower():
                botao_escolhido = (nome, val)
            elif botao_escolhido is None and not texto_botao:
                botao_escolhido = (nome, val)
        elif tipo in ("checkbox", "radio"):
            if inp.has_attr("checked"):
                payload[nome] = str(inp.get("value") or "on")
        else:
            payload[nome] = str(inp.get("value") or "")

    payload.setdefault(form_id, form_id)
    if botao_escolhido:
        payload[botao_escolhido[0]] = botao_escolhido[1]
    if sobrepor:
        for k, v in sobrepor.items():
            if v is None:
                payload.pop(k, None)
            else:
                payload[k] = str(v)
    return action, payload


def sessao_expirada(resp: httpx.Response) -> bool:
    """Detecta se o SIGAA redirecionou para login/sessão expirada."""
    url_s = str(resp.url).lower()
    if any(m in url_s for m in ("/sso-server/login", "/sigaa/logar.do", "/sigaa/vertelalogin.do", "expirada.jsp")):
        return True
    txt = (resp.text or "").lower()
    if "sessão expirada" in txt or "sessao expirada" in txt:
        return True
    return False


# ── Login no CAS (um só caminho para o motor e para as leituras autenticadas) ──

STATUS_INDISPONIVEL = {429, 500, 502, 503, 504}
MAX_AVISOS_LOGIN = 5
RE_MANUTENCAO = re.compile(r"em manuten[cç][aã]o|sistema (?:temporariamente )?indispon[ií]vel|"
                           r"servi[cç]o indispon[ií]vel|service unavailable", re.I)
# Sinais de que o SIGAA leu os dados e não deixou entrar. Página vazia, cortada ou ilegível não é recusa.
RE_RECUSA_LOGIN = re.compile(r"senha|inv[aá]lid|incorret|n[ãa]o autorizad|credenciais|type=[\"']?password", re.I)
RE_CAPTCHA = re.compile(r"g-recaptcha|h-captcha|cf-turnstile|(?:name|id)=[\"'][^\"']*captcha", re.I)
RE_ACAO_MATRICULA_EXTRA = re.compile(r"'([^'\\]*matriculaExtraordinaria\.iniciar[^'\\]*)'")
ACAO_MATRICULA_EXTRA_PADRAO = "menu_form_menu_discente_discente_menu:A]#{ matriculaExtraordinaria.iniciar}"


class ResultadoLogin(NamedTuple):
    """`motivo`: "ok"; "rede" (sem resposta útil: vale tentar de novo); "recusado"
    (o SIGAA respondeu e não deixou entrar: insistir arrisca bloquear a conta);
    "inesperado" (página vazia ou irreconhecível: pode ser sobrecarga; poucas tentativas);
    "captcha" (o SIGAA pediu verificação humana: só a pessoa resolve, no navegador)."""
    motivo: str
    detalhe: str = ""
    html_portal: str = ""

    @property
    def ok(self) -> bool:
        return self.motivo == "ok"


def acao_menu_matricula_extra(html_portal: str) -> str:
    """`jscook_action` do menu Matrícula Extraordinária lido do próprio portal: o prefixo
    muda quando o SIGAA reorganiza o menu. Sem ele na página, vale o valor conhecido."""
    m = RE_ACAO_MATRICULA_EXTRA.search(html_portal or "")
    return m.group(1) if m else ACAO_MATRICULA_EXTRA_PADRAO


async def passar_avisos(client: httpx.AsyncClient, resp: httpx.Response, url_base: str) -> httpx.Response:
    """Depois do login o SIGAA pode mostrar um ou mais avisos com o botão "Continuar".
    Passa por eles sem marcar "não mostrar mais" (essa escolha é da pessoa)."""
    for _ in range(MAX_AVISOS_LOGIN):
        minusculo = resp.text.lower()
        if "form_menu_discente" in minusculo or "continuar" not in minusculo or "aviso" not in minusculo:
            break
        form = BeautifulSoup(resp.text, "html.parser").find("form")
        if form is None:
            break
        botoes = [i for i in form.find_all("input") if i.get("name") and (i.get("type") or "").lower() in ("submit", "image")]
        escolhido = next((b for b in botoes if "continuar" in str(b.get("value", "")).lower()), None)
        dados = {i.get("name"): i.get("value", "") for i in form.find_all("input")
                 if i.get("name") and (i.get("type") or "").lower() not in ("submit", "image", "checkbox", "radio", "button")}
        for b in ([escolhido] if escolhido is not None else botoes):
            dados[b["name"]] = b.get("value", "")
        resp = await client.post(urljoin(url_base + "/", form.get("action") or str(resp.url)), data=dados)
    return resp


async def autenticar(client: httpx.AsyncClient, urls: Dict[str, str], credenciais: CredenciaisSigaa) -> ResultadoLogin:
    """Entra pelo CAS e confere o Portal do Discente. Falhas de transporte sobem como
    `httpx.HTTPError`; quem chama decide se espera e tenta de novo."""
    resp = await client.get(urls["cas_login"])
    if resp.status_code in STATUS_INDISPONIVEL:
        return ResultadoLogin("rede", f"autenticação respondeu HTTP {resp.status_code}")
    soup = BeautifulSoup(resp.text, "html.parser")
    tokens = {}
    for nome in ("lt", "execution", "_eventId"):
        campo = soup.find("input", attrs={"name": nome})
        if campo:
            tokens[nome] = campo.get("value", "")
    if tokens or soup.find("input", attrs={"type": "password"}):
        resp_login = await client.post(
            urls["cas_login"],
            data={"username": credenciais.usuario, "password": credenciais.senha, "submit": "Submit", **tokens},
            headers={"Referer": str(resp.url)},
        )
    else:  # sem formulário: a sessão ainda vale ou a página veio quebrada. A senha não é enviada; o portal decide.
        resp_login = resp
    if resp_login.status_code in STATUS_INDISPONIVEL:
        return ResultadoLogin("rede", f"autenticação respondeu HTTP {resp_login.status_code}")
    await passar_avisos(client, resp_login, urls["sigaa_base"])

    portal = await client.get(urls["portal_discente"])
    if "form_menu_discente" in portal.text or "perfil-docente" in portal.text:
        return ResultadoLogin("ok", html_portal=portal.text)
    if portal.status_code in STATUS_INDISPONIVEL:
        return ResultadoLogin("rede", f"portal respondeu HTTP {portal.status_code}")
    if RE_MANUTENCAO.search(portal.text[:20000]) or RE_MANUTENCAO.search(resp_login.text[:20000]):
        return ResultadoLogin("rede", "o SIGAA informou manutenção")
    if RE_CAPTCHA.search(resp_login.text) or RE_CAPTCHA.search(portal.text):
        return ResultadoLogin("captcha", "o SIGAA pediu uma verificação humana (CAPTCHA)")
    if RE_RECUSA_LOGIN.search(portal.text) or (resp_login is not resp and RE_RECUSA_LOGIN.search(resp_login.text)):
        return ResultadoLogin("recusado", "login recusado pelo SIGAA")
    return ResultadoLogin("inesperado", "o SIGAA devolveu uma página vazia ou irreconhecível no login")


class SessaoPublicaSigaa:
    """Cliente assíncrono leve para páginas públicas do SIGAA (sem credenciais)."""

    def __init__(
        self,
        url_home: str = URL_PUBLIC_HOME,
        url_turmas: str = URL_PUBLIC_TURMAS,
        timeout: float = 15.0,
        opcoes_cliente: Optional[Dict[str, Any]] = None,
    ):
        self.url_home = url_home
        self.url_turmas = url_turmas
        self.timeout = timeout
        self._opcoes = dict(opcoes_cliente or {})
        self._client: Optional[httpx.AsyncClient] = None
        self._aquecida = False
        self._ultimo_html_form: Optional[str] = None

    def _garantir_cliente(self) -> httpx.AsyncClient:
        if self._client is None:
            kwargs: Dict[str, Any] = {
                "headers": HEADERS_NAVEGADOR,
                "timeout": httpx.Timeout(connect=min(5.0, self.timeout), read=self.timeout, write=min(5.0, self.timeout), pool=min(5.0, self.timeout)),
                "limits": httpx.Limits(max_connections=6, max_keepalive_connections=3, keepalive_expiry=60.0),
                "follow_redirects": True,
                **self._opcoes,
            }
            if "transport" not in kwargs and "verify" not in kwargs:
                kwargs["verify"] = ssl_context_compartilhado()
            self._client = httpx.AsyncClient(**kwargs)
        return self._client

    async def aquecer(self) -> None:
        """Warm-up obrigatório no `/sigaa/public/home.jsf` para estabelecer JSESSIONID."""
        cli = self._garantir_cliente()
        await cli.get(self.url_home)
        self._aquecida = True

    async def abrir_busca_turmas(self) -> str:
        cli = self._garantir_cliente()
        if not self._aquecida:
            await self.aquecer()
        resp = await cli.get(self.url_turmas)
        resp.raise_for_status()
        self._ultimo_html_form = resp.text
        return resp.text

    async def consultar_turmas_departamento(
        self,
        id_departamento: int,
        ano: int,
        periodo: int,
        nivel: str = "G",
    ) -> str:
        """Consulta turmas públicas reutilizando `ViewState` do formulário anterior sempre
        que possível (metade das requisições por ciclo)."""
        cli = self._garantir_cliente()
        if not self._aquecida:
            await self.aquecer()

        for tentativa in range(2):
            html_form = self._ultimo_html_form or await self.abrir_busca_turmas()
            montado = montar_submit_jsf(
                html_form,
                "formTurma",
                sobrepor={
                    "formTurma:inputNivel": nivel,
                    "formTurma:inputDepto": str(id_departamento),
                    "formTurma:inputAno": str(ano),
                    "formTurma:inputPeriodo": str(periodo),
                },
                texto_botao="Buscar",
            )
            if montado is None:
                self._ultimo_html_form = None
                if tentativa == 0:
                    continue
                raise RuntimeError("Formulário público de turmas (formTurma) não encontrado no SIGAA.")

            action, payload = montado
            url_post = self.url_turmas if not action else (
                action if action.startswith("http") else f"{URL_SIGAA_BASE}{action}"
            )
            resp = await cli.post(
                url_post,
                data=payload,
                headers={"Content-Type": "application/x-www-form-urlencoded", "Referer": self.url_turmas},
            )
            resp.raise_for_status()
            if "/public/home.jsf" in str(resp.url) or "não está mais ativa" in resp.text.lower():
                self._ultimo_html_form = None
                self._aquecida = False
                if tentativa == 0:
                    await self.aquecer()
                    continue
                raise RuntimeError("Sessão pública do SIGAA expirou durante a consulta.")

            # Reaproveita o ViewState da própria página de resultado quando ela ainda contém formTurma
            if 'id="formTurma"' in resp.text or "formTurma:inputDepto" in resp.text:
                self._ultimo_html_form = resp.text
            else:
                self._ultimo_html_form = None
            return resp.text

        raise RuntimeError("Não foi possível consultar turmas públicas no SIGAA.")

    async def fechar(self) -> None:
        if self._client is not None:
            try:
                await self._client.aclose()
            finally:
                self._client = None
                self._aquecida = False
                self._ultimo_html_form = None

    async def __aenter__(self) -> "SessaoPublicaSigaa":
        return self

    async def __aexit__(self, *args) -> None:
        await self.fechar()


class SessaoAutenticadaSigaa:
    """Sessão HTTPX autenticada no CAS/SIGAA para leituras (Minha Matrícula) e
    operações acadêmicas transacionais. Credenciais ficam apenas em memória."""

    def __init__(
        self,
        credenciais: CredenciaisSigaa,
        urls: Optional[Dict[str, str]] = None,
        timeout: float = 15.0,
        opcoes_cliente: Optional[Dict[str, Any]] = None,
    ):
        self.credenciais = credenciais
        self.urls = {
            "cas_login": URL_CAS_LOGIN,
            "portal_discente": URL_PORTAL_DISCENTE,
            "turmas_discente": URL_TURMAS_DISCENTE,
            "sigaa_base": URL_SIGAA_BASE,
            **(urls or {}),
        }
        self.timeout = timeout
        self._opcoes = dict(opcoes_cliente or {})
        self._client: Optional[httpx.AsyncClient] = None
        self.autenticada = False
        self.ultimo_portal_html = ""

    def _garantir_cliente(self) -> httpx.AsyncClient:
        if self._client is None:
            kwargs: Dict[str, Any] = {
                "headers": HEADERS_NAVEGADOR,
                "timeout": httpx.Timeout(connect=min(5.0, self.timeout), read=self.timeout, write=min(5.0, self.timeout), pool=min(5.0, self.timeout)),
                "limits": httpx.Limits(max_connections=6, max_keepalive_connections=3, keepalive_expiry=60.0),
                "follow_redirects": True,
                **self._opcoes,
            }
            if "transport" not in kwargs and "verify" not in kwargs:
                kwargs["verify"] = ssl_context_compartilhado()
            self._client = httpx.AsyncClient(**kwargs)
        return self._client

    async def login(self) -> Tuple[bool, str]:
        """Autentica no CAS e valida acesso ao Portal do Discente."""
        if not self.credenciais.usuario or not self.credenciais.senha:
            return False, "Credenciais incompletas (informe matrícula e senha)."
        cli = self._garantir_cliente()
        self.autenticada = False
        try:
            r = await autenticar(cli, self.urls, self.credenciais)
        except httpx.HTTPError as e:
            return False, f"Falha de comunicação com o SIGAA ({type(e).__name__})."
        if r.ok:
            self.autenticada = True
            self.ultimo_portal_html = r.html_portal
            return True, "ok"
        if r.motivo == "captcha":
            return False, "O SIGAA pediu uma verificação humana (CAPTCHA). Entre uma vez pelo navegador e tente de novo."
        if r.motivo == "rede":
            return False, f"SIGAA indisponível no momento ({r.detalhe}). Tente de novo em alguns minutos."
        return False, "Login recusado pelo SIGAA. Confira matrícula e senha."

    async def abrir_portal(self) -> str:
        cli = self._garantir_cliente()
        resp = await cli.get(self.urls["portal_discente"])
        if sessao_expirada(resp):
            ok, msg = await self.login()
            if not ok:
                raise RuntimeError(msg)
            return self.ultimo_portal_html
        self.ultimo_portal_html = resp.text
        return resp.text

    async def acionar_menu_discente(self, jscook_action: str) -> httpx.Response:
        """Dispara uma ação do `menu:form_menu_discente` (ex: Atestado de Matrícula,
        Retirada de Matrícula, Trancamento) via HTTPX POST direto."""
        html = self.ultimo_portal_html or await self.abrir_portal()
        match_id = RE_ID_DISCENTE.search(html)
        matches_vs = RE_VIEWSTATE.findall(html)
        if not match_id or not matches_vs:
            html = await self.abrir_portal()
            match_id = RE_ID_DISCENTE.search(html)
            matches_vs = RE_VIEWSTATE.findall(html)
        if not match_id or not matches_vs:
            raise RuntimeError("Não foi possível localizar o menu do Portal do Discente no SIGAA.")

        cli = self._garantir_cliente()
        resp = await cli.post(
            self.urls["portal_discente"],
            data={
                "menu:form_menu_discente": "menu:form_menu_discente",
                "id": match_id.group(1),
                "jscook_action": jscook_action,
                "javax.faces.ViewState": matches_vs[-1],
            },
            headers={"Content-Type": "application/x-www-form-urlencoded", "Referer": self.urls["portal_discente"]},
        )
        return resp

    async def get(self, url: str) -> httpx.Response:
        cli = self._garantir_cliente()
        return await cli.get(url)

    async def post(self, url: str, data: Dict[str, Any], referer: Optional[str] = None) -> httpx.Response:
        cli = self._garantir_cliente()
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        if referer:
            headers["Referer"] = referer
        return await cli.post(url, data=data, headers=headers)

    async def fechar(self) -> None:
        if self._client is not None:
            try:
                await self._client.aclose()
            finally:
                self._client = None
                self.autenticada = False

    async def __aenter__(self) -> "SessaoAutenticadaSigaa":
        return self

    async def __aexit__(self, *args) -> None:
        await self.fechar()
