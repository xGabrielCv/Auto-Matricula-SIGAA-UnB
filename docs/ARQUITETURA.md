# Arquitetura — SIGAA Sniper 8.0.0

## 1. Visão Geral

O **SIGAA Sniper 8.0.0** preserva integralmente sua arquitetura leve, local e independente em Python (**HTTPX assíncrono + asyncio + BeautifulSoup + SQLite + biblioteca padrão**), sem exigir bancos externos, brokers distribuídos ou automação pesada de navegador. Desde a 7.1.0, consolida a máquina de estados transacional atômica (`BEGIN IMMEDIATE`), o isolamento estrito Demo/DRY RUN/Real (`minha_matricula_demo.json`, `conta_hash`), o `LimitadorTaxaGlobal` compartilhado entre módulos, a otimização SQLite (`idx_leituras_cob`) e a paridade completa entre Web, GUI Tkinter e Terminal.

```
┌────────────────────────────────────────────────────────────────────────────┐
│                   Três Interfaces (Mesmo Núcleo Compartilhado)             │
│   🌐 Interface Web (http.server + SPA)  |  🖥️ GUI Tkinter  |  ⌨️ Terminal │
└───────────────────────────────┬────────────────────────────────────────────┘
                                │
                 ┌──────────────▼──────────────┐
                 │  BarramentoEventos (local)  │  (dedup + isolamento)
                 └──────────────┬──────────────┘
 ┌──────────────┬───────────────┼───────────────┬──────────────┬─────────────┐
 ▼              ▼               ▼               ▼              ▼             ▼
Catálogo    Planejador    Minha Matrícula   Operações     Motor HTTPX   Benchmarks &
(SQLite)    (Bitmask      (Snapshot +       Acadêmicas    (Workers +    Recursos
Público     105-bit +     Grade Semanal +   (SQLite WAL   Disjuntor +   (Win32 API +
sem login   MRV + B&B)    Conflitos)        Transacional) Token Bucket) SIGAA Sim.)
 └──────────────┴───────────────┴───────────────┴──────────────┴─────────────┘
                                │
                 ┌──────────────▼──────────────┐
                 │  SessaoPublica / Autenticada│  (HTTPX + SSLContext cache)
                 │  Proteção + Cofre DPAPI     │  (Credenciais só em memória)
                 └─────────────────────────────┘
```

## 2. Módulos Principais (`app/core/`)

| Camada | Módulos | Responsabilidade |
|---|---|---|
| **Motor de Automação** | `engine.py`, `runner.py`, `factory.py`, `protecao.py`, `regras.py`, `relogio.py` | Workers assíncronos HTTPX, parser híbrido, dupla trava DRY RUN, supervisor, disjuntor, token bucket, Retry-After, encerramento gracioso. |
| **Sessão HTTPX** | `sigaa_session.py` | `SessaoPublicaSigaa` (warm-up `/public/home.jsf` + reuso de `ViewState`), `SessaoAutenticadaSigaa` (CAS + JSF `jscook_action`) e `SSLContext` compartilhado. |
| **Eventos** | `eventos.py` | `BarramentoEventos` thread-safe com deduplicação por janela e isolamento de falhas por assinante. |
| **Domínio Acadêmico** | `horarios.py`, `requisitos.py`, `departamentos.py` | Tabela oficial de horários da UnB com **bitmask 105-bit** (O(1) para choques, janelas e dias), parser booleano `E`/`OU`/DNF de pré/co-requisitos e cache de departamentos por `mtime`. |
| **Catálogo & Matrícula** | `catalogo.py`, `minha_matricula.py`, `calendario.py` | Catálogo SQLite WAL de fontes públicas, sincronização real de Minha Matrícula com 6 estados explícitos e calendário UnB com SAA + `.ics`. |
| **Planejamento** | `planejador.py` | Múltiplos planos, otimizador local (bitmask + MRV + branch-and-bound) e conversão segura para tarefas do motor. |
| **Operações Transacionais** | `operacoes_academicas.py` | Máquina de estados SQLite WAL para troca, retirada e trancamento (experimental), idempotência, limiar de irreversibilidade (`incerta`) e crash recovery sem reenvio automático. |
| **Desempenho & Telemetria** | `resource_monitor.py`, `benchmarks.py`, `telemetria.py`, `historico.py`, `alertas.py` | Medição real app vs sistema (Win32 ctypes), 12+ benchmarks contra SIGAA simulado, rollup de telemetria >1h e histórico SQLite WAL. |
| **Segurança & Config** | `config.py`, `credentials.py`, `cofre.py`, `suporte.py`, `auditoria.py`, `validadores.py`, `seguranca_config.py`, `disclaimer.py` | Migração versionada v3→v4, credenciais em memória, DPAPI 64-bit seguro, mascaramento PII, trilha de auditoria JSONL. |

### Opções das três interfaces

`OPCOES`, em `app/core/esquema.py`, descreve cada opção uma única vez (chave, rótulo, tipo, limites, ajuda). A Web (`data-opcoes`), a interface gráfica (`app/gui/opcoes.py`) e o terminal (`menu_opcoes`) desenham essa lista, e todos gravam por `aplicar_opcoes()`. **Opção nova = uma linha em `OPCOES` e um valor padrão em `config.py`.**

O terminal usa `app/terminal/teclado.py`: `novo_menu()`, `opcao()` e `ler_escolha()`. Sem um terminal de verdade (entrada redirecionada), os menus voltam a ser texto e `input()`.

## 3. Maturidade das Funcionalidades (Transparência)

| Funcionalidade | Estado | Observação |
|---|---|---|
| Motor de monitoramento & matrícula extraordinária (HTTPX) | **Estável** | Preservado da v6.2.0 com correções de concorrência e graceful shutdown. |
| Catálogo acadêmico local (cache SQLite + busca + filtros) | **Estável** | Atualização via portal público do SIGAA (sem login) + modo offline/demo. |
| Planejador + otimizador 105-bit + integração ao motor | **Estável** | 100% local e determinístico; nunca inicia execução sem autorização. |
| Minha Matrícula + grade semanal + conflitos | **Estável / Dependente de HTML do SIGAA** | Sincronização via HTTPX testada com fixtures reais da UnB; fallback automático para o portal. |
| Calendário Acadêmico UnB + exportação `.ics` | **Estável** | Atualizações automáticas exigem revisão manual (`conferido=True`). |
| Central de Benchmarks & Monitoramento de Recursos | **Estável (Simulado)** | 100% contra SIGAA simulado local; medições de processo/sistema reais via API Win32. |
| Troca de turma e Retirada de disciplina | **Avançada / Ação Irreversível** | DRY RUN padrão + confirmação explícita obrigatória + limiar `incerta`. Recomenda-se validar primeiro em DRY RUN. |
| Trancamento de disciplina | **Experimental (Desabilitado por padrão)** | Fluxo ainda não validado no SIGAA real da UnB; permanece fail-closed e bloqueado até ativação consciente. |

---

## 4. Diretriz Permanente de Organização do Repositório

> **A raiz do SIGAA Sniper deve permanecer minimalista.** Novos arquivos técnicos, scripts, documentação, ferramentas de desenvolvimento, testes e configurações de build devem ser organizados em seus respectivos diretórios (`app/`, `docs/`, `tools/`, `tests/`). Apenas arquivos essenciais ao usuário final ou exigidos por ferramentas e convenções do projeto devem permanecer na raiz (`README.md`, `.gitignore`, `SIGAA-Sniper.exe`, `SIGAA-Sniper.zip`, `run.bat`, `main.py`, `requirements.txt`).
