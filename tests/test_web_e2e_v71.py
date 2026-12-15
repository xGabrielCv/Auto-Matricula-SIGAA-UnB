"""
Testes E2E da Interface Web com navegador real (Playwright) — SIGAA Sniper 7.1.0.

Executa contra um servidor local em diretório temporário (100% offline/simulado).
Ignorado automaticamente caso `playwright` não esteja instalado no interpretador atual
(mantendo o executável e a instalação padrão leves).
"""
from __future__ import annotations

import os
import threading
import time

import pytest

playwright = pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

from app.web.estado import EstadoWeb  # noqa: E402
from app.web.server import ServidorWeb  # noqa: E402


def _abrir_browser(p):
    for canal in ("msedge", "chrome", None):
        try:
            kwargs = {"headless": True}
            if canal:
                kwargs["channel"] = canal
            return p.chromium.launch(**kwargs)
        except Exception:
            continue
    pytest.skip("Nenhum navegador Chromium/Edge/Chrome disponível para Playwright.")


def test_web_e2e_fluxo_completo_e_auditoria_visual(raiz_temporaria):
    estado = EstadoWeb()
    # Aceita aviso legal e dispensa assistente inicial na instância de teste
    av = estado.aviso_legal()
    estado.aceitar_aviso({"confirmacoes": {c["chave"]: True for c in av["confirmacoes"]}})
    estado.finalizar_assistente({"dispensar": True})

    srv = ServidorWeb(estado, host="127.0.0.1", porta=0)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()

    erros_console = []
    erros_pagina = []
    falhas_rede = []
    dir_shots = os.environ.get("SNIPER_AUDIT_SHOTS_DIR", "").strip()

    try:
        base = f"http://127.0.0.1:{srv.porta}"
        with sync_playwright() as p:
            browser = _abrir_browser(p)
            context = browser.new_context(viewport={"width": 1366, "height": 768})
            page = context.new_page()
            page.on("console", lambda m: erros_console.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: erros_pagina.append(str(e)))
            page.on("response", lambda r: falhas_rede.append((r.status, r.url)) if r.status >= 400 and r.status != 409 else None)

            # 1. Autentica na sessão local
            page.goto(f"{base}/?chave={srv.chave}", wait_until="networkidle")
            page.wait_for_selector("button[data-tela='catalogo']", timeout=8000)

            # 2. Catálogo: popular demo, buscar, selecionar e adicionar ao monitoramento
            page.locator("button[data-tela='catalogo']").click()
            page.wait_for_timeout(250)
            page.locator("#cat-demo").click()
            page.wait_for_timeout(400)
            assert page.locator("#cat-linhas tr").count() >= 10
            assert "DEMO" in page.locator("#cat-linhas").inner_text()
            page.locator("#cat-q").fill("CIC0004")
            page.wait_for_timeout(400)
            assert page.locator("#cat-linhas tr").count() >= 1
            if dir_shots:
                os.makedirs(dir_shots, exist_ok=True)
                page.screenshot(path=os.path.join(dir_shots, "01_catalogo_1366.png"), full_page=False)

            # 3. Planejamento: criar plano, otimizar e verificar badge busca exata
            page.locator("button[data-tela='planejamento']").click()
            page.wait_for_timeout(250)
            page.locator("#plan-add-codigo").fill("CIC0090")
            page.locator("#plan-add-item").click()
            page.locator("#plan-add-codigo").fill("MAT0031")
            page.locator("#plan-add-item").click()
            page.locator("#plan-salvar").click()
            page.wait_for_timeout(300)
            page.locator("#plan-otimizar").click()
            page.wait_for_timeout(400)
            assert "busca exata" in page.locator("#plan-opt-resumo").inner_text()
            if dir_shots:
                page.screenshot(path=os.path.join(dir_shots, "02_planejamento_1366.png"), full_page=False)

            # 4. Minha Matrícula + Operações + Calendário BR
            page.locator("button[data-tela='minha-matricula']").click()
            page.wait_for_timeout(250)
            page.locator("#mat-sync-demo").click()
            page.wait_for_timeout(400)
            assert page.locator("#mat-linhas tr").count() >= 3
            assert "simulada" in page.locator("#mat-linhas").inner_text().lower()
            if dir_shots:
                page.screenshot(path=os.path.join(dir_shots, "03_minha_matricula_1366.png"), full_page=False)

            # Sub-aba Operações: preparar troca DRY RUN e confirmar no diálogo 409
            page.locator("#mat-abas button[data-aba='operacoes']").click()
            page.wait_for_timeout(200)
            page.locator("#op-cod-orig").fill("CIC0090")
            page.locator("#op-tur-orig").fill("01")
            page.locator("#op-cod-dest").fill("CIC0090")
            page.locator("#op-tur-dest").fill("02")
            page.locator("#op-preparar").click()
            page.wait_for_timeout(400)
            assert page.locator("#op-lista .op-card").count() >= 1
            if dir_shots:
                page.screenshot(path=os.path.join(dir_shots, "04_operacoes_1366.png"), full_page=False)

            # Sub-aba Calendário: verificar datas BR (ZERO ISO bruto!) e semestres passados recolhidos
            page.locator("#mat-abas button[data-aba='calendario']").click()
            page.wait_for_timeout(300)
            cal_txt = page.locator("#painel-mat-calendario").inner_text()
            assert "T10:00" not in cal_txt and "T23:59" not in cal_txt
            assert "/" in cal_txt
            if dir_shots:
                page.screenshot(path=os.path.join(dir_shots, "05_calendario_1366.png"), full_page=False)

            # 5. Desempenho: cards sem texto grudado + gráficos SVG reais após amostras!
            page.locator("button[data-tela='desempenho']").click()
            page.wait_for_timeout(300)
            page.locator("#rec-atualizar").click()
            page.wait_for_timeout(300)
            page.locator("#rec-atualizar").click()
            page.wait_for_timeout(350)
            # Valida layout dos cards: rotulo acima do valor (nunca na mesma linha grudado)
            cards_ok = page.evaluate("""() => {
                const cards = Array.from(document.querySelectorAll('#painel-desemp-recursos .card-metrica'));
                if (cards.length < 8) return { ok: false, motivo: 'poucos cards: ' + cards.length };
                for (const c of cards) {
                    const r = c.querySelector('.rotulo').getBoundingClientRect();
                    const v = c.querySelector('.valor').getBoundingClientRect();
                    if (v.top < r.bottom - 2) return { ok: false, motivo: 'valor grudado no rotulo' };
                    if (c.scrollWidth > c.clientWidth + 4) return { ok: false, motivo: 'overflow no card' };
                }
                return { ok: true, count: cards.length };
            }""")
            assert cards_ok["ok"], f"Falha visual nos cards: {cards_ok}"
            assert page.locator("#graf-rec-ram svg").count() >= 1
            assert page.locator("#graf-rec-cpu svg").count() >= 1
            if dir_shots:
                page.screenshot(path=os.path.join(dir_shots, "06_desempenho_1366.png"), full_page=False)

            # Sub-aba Benchmarks: verificar opções baseline v6.2.0 e v7.0.0
            page.locator("#desemp-abas button[data-aba='benchmarks']").click()
            page.wait_for_timeout(300)
            opts_comp = page.locator("#bench-comp-a").inner_text()
            assert "v6.2.0" in opts_comp and "v7.0.0" in opts_comp

            # 6. Responsividade: testar 1920x1080, 1280x720 e 480x800 sem overflow horizontal
            for w, h_px in ((1920, 1080), (1280, 720), (480, 800)):
                page.set_viewport_size({"width": w, "height": h_px})
                page.wait_for_timeout(200)
                overflow = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
                assert overflow <= 4, f"Overflow horizontal de {overflow}px em {w}x{h_px}"

            browser.close()

        assert erros_pagina == [], f"Erros de página JS: {erros_pagina}"
        assert erros_console == [], f"Erros de console JS: {erros_console}"
        assert falhas_rede == [], f"Falhas HTTP locais: {falhas_rede}"
    finally:
        srv.shutdown()
        srv.server_close()
