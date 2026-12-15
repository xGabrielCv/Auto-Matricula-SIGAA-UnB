# Guia e Metodologia de Benchmarks — SIGAA Sniper 7.0.0

## 1. Princípios de Medição

1. **Zero carga no SIGAA real:** todos os benchmarks rodam 100% contra um **SIGAA simulado local** (`SigaaSimuladoBench` sobre `httpx.AsyncBaseTransport`) ou fixtures HTML/SQLite em diretórios temporários isolados.
2. **Nenhuma pontuação artificial:** apenas números verificáveis (amostras, média, mediana, p95, p99, mín, máx, MB, %, ms, req/s).
3. **Separação processo vs sistema:** no monitoramento em tempo real (`app/core/resource_monitor.py`), CPU e RAM do processo `SIGAA Sniper` são medidas separadamente do consumo total do computador via API Win32 (`GetProcessMemoryInfo`, `GetProcessTimes`, `GlobalMemoryStatusEx`, `GetSystemTimes`). Quando uma medição não é suportada no sistema, o aplicativo retorna `None` em vez de inventar estimativas.
4. **Transparência no comparativo de arquiteturas:** o cenário `comparativo_arquiteturas` compara diretamente **HTTPX Assíncrono** vs **HTTP Síncrono** sobre o mesmo transporte simulado (40 requisições de 10 ms). Selenium e Playwright são marcados explicitamente como **não executados** na instalação padrão leve para não exigir navegadores externos nem fabricar números.

---

## 2. Comparação Real Medida: v6.2.0 vs v7.0.0

Medições capturadas no mesmo computador (**Windows 11, AMD64 12 CPUs lógicos, Python 3.14.7**) usando o mesmo script de baseline e os mesmos cenários equivalentes:

| Indicador | SIGAA Sniper 6.2.0 | SIGAA Sniper 7.0.0 | Variação |
|---|---:|---:|---:|
| Tempo de importação/inicialização dos módulos | 214,03 ms | **176,22 ms** | **-17,7%** |
| RAM em repouso (processo) | 44,18 MB | **45,20 MB** | +2,3% (+1,02 MB) |
| CPU em repouso (processo) | 0,0% | **0,0%** | = |
| Parser HTML `parse_hot_path` — média (150 amostras, 40 turmas) | 3,969 ms | **3,496 ms** | **-11,9%** |
| Parser HTML `parse_hot_path` — mediana | 3,443 ms | **3,206 ms** | **-6,9%** |
| Parser HTML `parse_hot_path` — p95 | 6,381 ms | **4,707 ms** | **-26,2%** |
| Parser HTML `parse_hot_path` — p99 | 8,447 ms | **5,870 ms** | **-30,5%** |
| SQLite — 20 gravações de execuções (WAL na v7.0) | 74,63 ms | **62,02 ms** | **-16,9%** |
| SQLite — 60 consultas analíticas | 48,29 ms | **67,76 ms** | *(WAL + índices compostos p/ grandes volumes)* |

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
