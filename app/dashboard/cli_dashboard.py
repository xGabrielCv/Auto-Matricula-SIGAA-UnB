"""
Dashboard de terminal — reescrita de legacy/base_v4.0/dashboard_sniper.py
usando o ColetorMetricas auditado (app/dashboard/metrics.py) em vez da lógica
antiga com bugs de métrica. Visual equivalente (rich), números confiáveis.
"""
from __future__ import annotations

import re
import time

from rich.align import Align
from rich.console import Console, Group
from rich.layout import Layout
from rich.live import Live
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from app.dashboard.metrics import ColetorMetricas, LogTailer, formatar_uptime
from app.utils.paths import caminho as caminho_projeto

SEM_DADOS = "[dim]sem dados[/]"
LARGURA_COMPLETA = 110
MAX_ALVOS = 8  # linhas de disciplina no painel; as com vaga ou tentativa vêm primeiro


def _fmt(valor, sufixo="", casas=1):
    return f"{valor:.{casas}f}{sufixo}" if valor is not None else SEM_DADOS


def _fmt_ms(valor):
    return f"{valor:.0f} ms" if valor is not None else SEM_DADOS


def _texto_saude(saude: dict) -> str:
    # Se-elif em vez de dict literal: um dict literal avaliaria as f-strings de
    # TODOS os status de uma vez (mesmo os não escolhidos), e taxa_erro é None
    # quando status="aguardando_trafego" — formatá-lo com :.0% quebraria sempre.
    status = saude["status"]
    if status == "estavel":
        return "[bold white on green] ESTÁVEL [/]"
    if status == "degradado":
        return f"[bold black on yellow] DEGRADADO ({saude['taxa_erro']:.0%}) [/]"
    if status == "critico":
        return f"[bold white on red] CRÍTICO ({saude['taxa_erro']:.0%}) [/]"
    return "[bold yellow]aguardando[/]"


def gerar_painel_topo(coletor: ColetorMetricas, snap: dict = None, largura: int = LARGURA_COMPLETA) -> Panel:
    """Sempre três linhas de números; em terminal estreito ficam só os principais, sem quebrar nem cortar."""
    m = coletor.snapshot()
    atual = [f"[b]Requisições:[/] [cyan]{_fmt(m['rps_atual'], '/s')}[/]", f"[b]Buscas:[/] [yellow]{_fmt(m['bps_atual'], '/s')}[/]",
             f"[b]Resposta:[/] [cyan]{_fmt_ms(m['latencia_recente_ms'])}[/]", f"[b]Conexão:[/] {_texto_saude(m['saude'])}"]
    buscas, tempo = f"[b]Buscas feitas:[/] [magenta]{m['total_buscas']}[/]", f"[b]Rodando há:[/] {formatar_uptime(m['uptime_bot_seg'])}"
    if largura >= LARGURA_COMPLETA:
        linhas = [atual,
                  [f"Média: [blue]{_fmt(m['avg_rps'], '/s')}[/]", f"Média: [blue]{_fmt(m['avg_bps'], '/s')}[/]",
                   f"Média: [blue]{_fmt_ms(m['latencia_media_ms'])}[/]", tempo],
                  [f"Total: {m['total_reqs']}", buscas, f"Mín/máx: {_fmt_ms(m['latencia_min_ms'])} / {_fmt_ms(m['latencia_max_ms'])}"
                   if m["latencia_min_ms"] is not None else f"Mín/máx: {SEM_DADOS}", f"Falhas de rede: {m['total_reqs_falha_rede']}"]]
    else:
        linhas = [[atual[1], atual[2]], [atual[3], tempo], [buscas, f"Falhas de rede: {m['total_reqs_falha_rede']}"]]
    grid = Table.grid(expand=True)
    for _ in linhas[0]:
        grid.add_column(justify="center", ratio=1, no_wrap=True)
    for linha in linhas:
        grid.add_row(*linha)
    if snap is not None:
        from app.dashboard.analise import sparklines, tendencia_em_texto
        ultimos, cabem = sparklines(snap["telemetria"]["pontos"]), max(10, min(60, largura - 34))
        grid = Group(grid, f" [b]Resposta, último minuto:[/] [cyan]{tendencia_em_texto(ultimos['p50'], cabem)}[/]",
                     f" [b]Buscas/s, último minuto:[/] [yellow]{tendencia_em_texto(ultimos['rps'], cabem)}[/]")
    return Panel(grid, title="[bold white]⚡ RADAR DE TRÁFEGO E TELEMETRIA[/]", style="blue")


def gerar_tabela_workers(coletor: ColetorMetricas) -> Panel:
    m = coletor.snapshot()
    table = Table(expand=True, show_header=True, header_style="bold magenta", box=None)
    table.add_column("Worker", justify="center", width=8)
    table.add_column("Erros", justify="center", width=8)
    table.add_column("Buscas", justify="center", width=10)
    table.add_column("Última Ação", justify="left")
    table.add_column("Latência", justify="center", width=12)
    table.add_column("Ocioso", justify="center", width=15)

    agora_real = time.time()

    def worker_sort(key):
        m2 = re.match(r"^W(\d+)$", key)
        return int(m2.group(1)) if m2 else 9999

    for w_id in sorted(m["workers"].keys(), key=worker_sort):
        w = m["workers"][w_id]
        ocioso = agora_real - w["timestamp"]
        str_ocioso = f"{ocioso:.1f}s" if ocioso <= 5.0 else f"[bold red]{ocioso:.1f}s (Sleep)[/]"

        lat = w["latencia"]
        cor_lat = {"verde": "green", "amarelo": "yellow", "vermelho": "red"}.get(w.get("cor_lat"), "white")
        str_lat = f"[{cor_lat}]{lat} ms[/]" if lat > 0 else "-"

        err_c = w["erros_count"]
        str_erros = f"[bold red]{err_c}[/]" if err_c > 0 else "[dim]0[/]"

        table.add_row(f"[bold]{w_id}[/]", str_erros, str(w["buscas_feitas"]), escape(w["ultima_acao"]), str_lat, str_ocioso)

    return Panel(table, title="[bold white]🤖 ESQUADRÃO DE SNIPERS[/]", style="cyan")


def gerar_painel_vagas(coletor: ColetorMetricas) -> Panel:
    m = coletor.snapshot()
    if not m["registro_vagas"]:
        return Panel(Align.center("\n[dim italic]Aguardando o surgimento de vagas...[/]"), title="[bold green]🎯 REGISTRO DE EVENTOS (VAGAS)[/]", style="green")
    return Panel(escape("\n".join(m["registro_vagas"])), title="[bold green]🎯 REGISTRO DE EVENTOS (VAGAS)[/]", style="green")


def gerar_painel_erros(coletor: ColetorMetricas) -> Panel:
    m = coletor.snapshot()
    if not m["log_erros"]:
        return Panel(Align.center("\n[dim green]Sistema rodando liso e sem falhas.[/]"), title="[bold red]⚠️ EXCEÇÕES E FALHAS[/]", style="red")
    return Panel(escape("\n".join(m["log_erros"])), title="[bold red]⚠️ EXCEÇÕES E FALHAS[/]", style="red")


COR_ESTADO_ALVO = {"vaga": "bold green", "matriculada": "bold green", "simulada": "green", "tentando": "bold yellow",
                   "bloqueada": "bold red", "departamento_indisponivel": "red", "falha": "yellow"}


def gerar_painel_alvos(snap: dict) -> Panel:
    """Estado de cada disciplina, vindo direto do motor (sugestão 019)."""
    from app.dashboard.analise import descrever_fase, tempo_relativo
    # Sem bordas internas: elas ocupavam o espaço das últimas disciplinas, que não apareciam.
    table = Table(expand=True, show_header=True, header_style="bold magenta", box=None)
    for titulo, justificar in (("Disciplina", "left"), ("Estado", "left"), ("Vagas", "center"),
                               ("Última leitura", "center"), ("Buscas", "center"), ("Vaga vista", "center")):
        table.add_column(titulo, justify=justificar, no_wrap=True)
    alvos = snap["alvos"]
    if len(alvos) > MAX_ALVOS:
        alvos = sorted(alvos, key=lambda a: a["estado"] not in COR_ESTADO_ALVO)
    for a in alvos[:MAX_ALVOS]:
        cor = COR_ESTADO_ALVO.get(a["estado"], "white")
        table.add_row(escape(a["chave"]), f"[{cor}]{a['estado_rotulo']}[/]", "—" if a["vagas"] is None else str(a["vagas"]),
                      tempo_relativo(a["ultima_leitura"]), str(a["buscas"]), str(a["vagas_vistas"]))
    resto = len(alvos) - MAX_ALVOS
    return Panel(table, title=f"[bold white]📚 DISCIPLINAS — {escape(descrever_fase(snap)['texto'])}[/]", style="magenta",
                 subtitle=f"e mais {resto} disciplina(s) em busca" if resto > 0 else None)


def criar_console() -> Console:
    # legacy_windows=False evita uma falha real encontrada em testes: em alguns
    # terminais Windows (cp1252), o modo "legacy" do rich tenta escrever emojis
    # direto pela API do console e quebra com UnicodeEncodeError.
    return Console(legacy_windows=False)


def montar_layout(com_rodape: bool = False, qtd_alvos: int = 0) -> Layout:
    layout = Layout()
    partes = [Layout(name="topo", size=7 if qtd_alvos else 5)]
    if qtd_alvos:
        partes.append(Layout(name="alvos", size=min(qtd_alvos, MAX_ALVOS) + 3))
    partes += [Layout(name="meio"), Layout(name="base", size=10)]
    if com_rodape:
        partes.append(Layout(name="rodape", size=4))
    layout.split(*partes)
    layout["base"].split_row(Layout(name="vagas", ratio=2), Layout(name="erros", ratio=1))
    return layout


def atualizar_layout(layout: Layout, coletor: ColetorMetricas, rodape=None, snap=None, tamanho=None) -> None:
    """`tamanho` = (colunas, linhas) do terminal agora: o painel se ajusta se a janela mudar de tamanho."""
    largura, altura = tamanho or (LARGURA_COMPLETA, 40)
    layout["base"].size = 10 if altura >= 36 else 5 if largura >= LARGURA_COMPLETA else 6
    fixas = sum(parte.size or 0 for parte in layout.children if parte.name != "meio")
    layout["meio"].visible = altura - fixas >= 4  # sem espaço, os workers saem antes das disciplinas
    layout["topo"].update(gerar_painel_topo(coletor, snap, largura))
    if snap is not None:
        try:
            layout["alvos"].update(gerar_painel_alvos(snap))
        except KeyError:
            pass
    layout["meio"].update(gerar_tabela_workers(coletor))
    layout["vagas"].update(gerar_painel_vagas(coletor))
    layout["erros"].update(gerar_painel_erros(coletor))
    if rodape is not None:
        layout["rodape"].update(rodape)


def main(arquivo_log: str = None) -> None:
    log_file = arquivo_log or caminho_projeto("data", "sigaa_sniper_audit.json")

    console = criar_console()
    console.clear()

    if not __import__("os").path.exists(log_file):
        console.print(f"Aguardando a criação do log em: {log_file}")
        while not __import__("os").path.exists(log_file):
            time.sleep(1)

    layout = montar_layout()
    tailer = LogTailer(log_file)
    coletor = ColetorMetricas()

    for linha in tailer.read_new_lines():
        coletor.processar_linha(linha, ao_vivo=False)

    with Live(layout, console=console, refresh_per_second=5):
        while True:
            novas = tailer.read_new_lines()
            if not novas:
                time.sleep(0.05)
            else:
                for linha in novas:
                    coletor.processar_linha(linha, ao_vivo=True)
            atualizar_layout(layout, coletor)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[ Sniper Dashboard ] Sessão finalizada pelo usuário.")
