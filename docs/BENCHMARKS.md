# Guia e Metodologia de Benchmarks — SIGAA Sniper 7.1.0

## 1. Princípios de Medição

1. **Zero carga no SIGAA real:** todos os benchmarks rodam 100% contra um **SIGAA simulado local** (`SigaaSimuladoBench` sobre `httpx.AsyncBaseTransport` ou servidor HTTP local em `127.0.0.1`) e fixtures em diretórios temporários isolados.
2. **Nenhuma pontuação artificial:** apenas números verificáveis (amostras, média, mediana, p95, p99, mín, máx, MB, %, ms, req/s).
3. **Separação processo vs sistema:** no monitoramento em tempo real (`app/core/resource_monitor.py`), CPU e RAM do processo `SIGAA Sniper` são medidas separadamente do consumo total do computador via API Win32 (`GetProcessMemoryInfo`, `GetProcessTimes`, `GlobalMemoryStatusEx`, `GetSystemTimes`). Quando uma medição não é suportada no sistema, o aplicativo retorna `None` em vez de inventar estimativas.
4. **Transparência no comparativo de arquiteturas:** na distribuição padrão leve (`.exe`), o benchmark embutido compara **HTTPX Assíncrono** vs **HTTP Síncrono** sem exigir navegadores externos. No ambiente de desenvolvimento (v7.1.0), executamos também o comparativo completo das **4 arquiteturas** (HTTPX Assíncrono, HTTP Síncrono, Playwright e Selenium) contra o mesmo servidor HTTP simulado local.

---

## 2. Comparação Real Medida: v6.2.0 vs v7.0.0 vs v7.1.0

Medições capturadas no mesmo computador (**Windows 11, AMD64 12 CPUs lógicos, Python 3.14.7**) usando o mesmo script de baseline e os mesmos cenários equivalentes:

| Indicador | SIGAA Sniper 6.2.0 | SIGAA Sniper 7.0.0 | SIGAA Sniper 7.1.0 | Variação (7.1 vs 6.2) |
|---|---:|---:|---:|---:|
| RAM em repouso (processo) | 44,18 MB | 45,21 MB | **46,93 MB** | +6,2% (+2,75 MB) |
| CPU em repouso (processo) | 0,0% | 0,0% | **0,0%** | = |
| Parser HTML `parse_hot_path` — média (150 amostras) | 3,969 ms | 3,436 ms | **3,573 ms** | **-10,0%** |
| Parser HTML `parse_hot_path` — mediana | 3,443 ms | 3,167 ms | **3,258 ms** | **-5,4%** |
| Parser HTML `parse_hot_path` — p95 | 6,381 ms | 5,001 ms | **5,043 ms** | **-21,0%** |
| Parser HTML `parse_hot_path` — p99 | 8,447 ms | 5,979 ms | **6,174 ms** | **-26,9%** |
| SQLite — 20 gravações de execuções | 74,63 ms | 65,16 ms | **56,04 ms** | **-24,9%** |
| SQLite — 60 consultas analíticas | 48,29 ms | 73,24 ms *(+51,7%)* | **29,27 ms** | **-39,4%** (**-60,0%** vs 7.0) |

### 2.1. SQLite Multi-Volume (`historico.db` v7.1.0 — `idx_leituras_cob` + `DELETE` + `synchronous=NORMAL`)

| Volume (`leituras_vagas`) | Gravação em lote | 3 consultas analíticas (`listar` + `resumo_por_dia` + `mapa_aberturas`) | Tamanho em disco |
|---:|---:|---:|---:|
| 100 linhas | 17,36 ms | **1,83 ms** | 48,0 KB |
| 1.000 linhas | 61,46 ms | **2,84 ms** | 180,0 KB |
| 10.000 linhas | 120,83 ms | **11,46 ms** | 1.176,0 KB |
| 100.000 linhas | 741,97 ms | **89,74 ms** | 11.708,0 KB |

### 2.2. Comparativo de 4 Arquiteturas (20 requisições locais simuladas, 10 ms de latência cada)

Executado contra o mesmo servidor `ThreadingHTTPServer` local em `127.0.0.1` servindo o mesmo HTML de turmas do SIGAA:

| Arquitetura | Inicialização do navegador | 20 operações simuladas | Tempo total | Relativo ao HTTPX Async |
|---|---:|---:|---:|---:|
| **HTTPX Assíncrono (SIGAA Sniper)** | 0 ms | **201,73 ms** | **201,73 ms** | **1,00×** |
| HTTP Síncrono (`httpx.Client`) | 0 ms | 326,34 ms | 326,34 ms | 1,62× |
| Playwright (Edge Headless) | 171,57 ms | 750,25 ms | 921,82 ms | 4,57× |
| Selenium (Edge Headless) | 3.032,55 ms | 749,06 ms | 3.781,61 ms | 18,75× |

### 2.3. Estabilidade Contínua (Stress Local de 20s)

- Duração real executada: **20,0 s** contínuos (**140.531 ciclos** de parsing HTML — equivalente a várias horas de polling normal em carga sintética concentrada; não substitui um teste de soak de 60+ min em tempo real, o que fica documentado como limitação).
- RAM inicial: `80,59 MB` · Média: `83,08 MB` · Pico/Final: `83,99 MB` (`+3,40 MB` acumulados em 140.531 ciclos) · Threads finais: `1` · Erros: `0`.

### Bateria Completa Simulada v7.0.0 (`perfil="completo"`, 13/13 cenários aprovados em 7,37 s)

| Cenário | Resultado | Indicadores medidos |
|---|---|---|
| Inicialização do motor | ✅ OK | Mediana `0,014 ms` (10 amostras) |
| Aplicação em repouso | ✅ OK | RAM `42,25 MB`, CPU `0,0%`, 1 thread |
| Execução simulada (10 workers) | ✅ OK | `165` buscas simuladas (`161,6 req/s` local), latência média `15,9 ms`, `0` confirmações indevidas |
| Processamento HTML | ✅ OK | Hot-path: mediana `3,772 ms` (`p95=5,716 ms`); Catálogo público (30 turmas): mediana `4,547 ms` |
| Concorrência local (10 workers) | ✅ OK | `166` buscas (`163,7 req/s`), delta RAM `+0,75 MB`, `0` confirmações indevidas |
| Falhas de conexão | ✅ OK | Recuperou após 3 timeouts consecutivos injetados |
| Expiração de sessão | ✅ OK | Detectou expiração e concluiu relogin automático (`2 logins, 1 relogin`) |
| Indisponibilidade (Circuit Breaker) | ✅ OK | Abriu em 3 falhas, parseou `Retry-After: 5s` e recuperou para fechado |
| Histórico SQLite | ✅ OK | 20 gravações em `63,99 ms`, 60 consultas em `72,23 ms` |
| Interface Web local | ✅ OK | API `estado+dashboard` (25 amostras): mediana `0,352 ms` (`p95=0,608 ms`) |
| Segurança DRY RUN | ✅ OK | `0` confirmações reais enviadas (fluxo simulado completo) |
| Longa duração (10 ciclos) | ✅ OK | Crescimento de RAM `+0,13 MB` (`58,74 → 58,88 MB`) |
| Comparativo HTTP Assíncrono vs Síncrono | ✅ OK | 40 reqs (10 ms): **HTTPX Assíncrono `23,55 ms`** vs **HTTP Síncrono `419,15 ms`** (**17,8×**) |

---

## 3. Como Executar pela Interface ou Código

- **Interface Web:** abra a aba **⚡ Desempenho → Central de Benchmarks**, escolha o perfil (*Rápido, Padrão, Completo, Estabilidade, Longa duração ou Personalizado*) e clique em **Executar benchmark**.
- **Interface Gráfica / Terminal:** aba **⚡ Desempenho** ou menu `[8] → [5]`.
- **Exportação:** CSV, JSON e relatório imprimível diretamente pela interface.
