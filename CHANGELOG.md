# Changelog — SIGAA Sniper

Todas as mudanças notáveis do projeto são documentadas neste arquivo.

## [7.0.0] — 2026-12-15

### ✨ Novidades principais
- **Catálogo Acadêmico Automático (`app/core/catalogo.py`)**: busca local em SQLite WAL por nome, código (com normalização sem zeros à esquerda, ex.: `cic4` → `CIC0004`), departamento, curso, professor, turma, semestre, turno, campus, local e vagas em cache; atualização controlada a partir das fontes públicas do SIGAA (sem login, com warm-up e reuso de `ViewState`), modo offline preservando última versão válida, detecção de semestre vigente/próximo e modo demo offline.
- **Minha Matrícula (`app/core/minha_matricula.py`)**: sincronização real via HTTPX (Atestado de Matrícula / Portal do Discente), grade semanal consolidada, cálculo de carga horária/créditos, detecção de conflitos e distinção explícita entre `confirmada`, `planejada`, `monitorada`, `pendente`, `desatualizada` e `incerta`.
- **Gerenciamento Avançado de Matrículas (`app/core/operacoes_academicas.py`)**: preparação, validação de contexto (semestre, conflitos, pré/co-requisitos, calendário) e execução transacional em SQLite WAL para **Troca de turma**, **Retirada de disciplina** (trava rígida de 1 checkbox, detecção da regra de 1 retirada por turma no portal) e **Trancamento de disciplina** (**EXPERIMENTAL — desabilitado por padrão**, fail-closed). Inclui proteção contra duplicação, DRY RUN padrão, consentimento explícito (`409 precisa_confirmar`), limiar de irreversibilidade (`incerta`) e recuperação segura ao reiniciar sem reenvio automático.
- **Planejamento Acadêmico Integrado (`app/core/planejador.py`)**: múltiplos planos nomeados, turmas principais e alternativas, prioridades, obrigatórias, professores preferidos/evitados, horários indisponíveis, restrições de turno e carga máxima, **otimizador local com máscara de bits de 105 bits (`app/core/horarios.py`) + MRV + branch-and-bound**, parser booleano de pré-requisitos/co-requisitos/equivalências (`app/core/requisitos.py`), importação/exportação JSON segura e conversão direta para o motor verificando disciplinas já matriculadas.
- **Calendário Acadêmico UnB (`app/core/calendario.py`)**: datas de referência 2026.1–2027.1, detecção controlada de atualizações na página pública da SAA/UnB, revisão manual obrigatória (`conferido`) e exportação para `.ics` (RFC 5545).
- **Nova aba Desempenho e Benchmarks (`app/core/resource_monitor.py`, `app/core/benchmarks.py`)**:
  - Monitoramento real diferenciando processo SIGAA Sniper vs sistema operacional (CPU, RAM, crescimento de memória, threads, workers, conexões, disco, SQLite, logs).
  - Central de Benchmarks 100% contra SIGAA simulado local (12 cenários obrigatórios + comparativo HTTPX Assíncrono vs HTTP Síncrono, 6 perfis, cancelamento seguro, comparação com baseline v6.2.0, detecção de regressões, histórico SQLite e exportação CSV/JSON/impressão).
- **Arquitetura interna desacoplada**: novo `BarramentoEventos` (`app/core/eventos.py`) com deduplicação e isolamento de falhas, e camada `SigaaSession` (`app/core/sigaa_session.py`) com `SSLContext` compartilhado.
- **Paridade nas três interfaces**: novos recursos integrados à Interface Web (`v7.js`), Interface Gráfica Tkinter (`v7_telas.py`) e Terminal (`menu.py`), com botões de ajuda `?` completos (`app/core/textos.py`).

### 🛠️ Correções estruturais, segurança e desempenho
- **Segurança DPAPI 64-bit (`app/core/cofre.py`)**: adicionados `argtypes`/`restype` explícitos em `CryptProtectData`, `CryptUnprotectData` e `LocalFree`, eliminando risco de truncamento de ponteiros em Windows 64 bits.
- **Encerramento gracioso mid-enrollment (`app/core/engine.py`)**: aguarda workers com tentativa de matrícula em trânsito antes de cancelar tarefas, evitando abortar POST de confirmação pela metade.
- **Thread-safety e concorrência (`app/core/engine.py`, `app/core/runner.py`)**: lock dedicado em `snapshot()`/`tentativas_publicas()`, prevenção de starvation em `meio_aberto` do `Disjuntor`, fechamento de tarefas antigas do supervisor e proteção contra `Event loop is closed`.
- **SQLite WAL e eliminação de write-locks em leitura (`app/core/historico.py`)**: inicialização única de schema, `PRAGMA journal_mode=WAL`, índices compostos `(execucao_id, chave, t)` e `(chave, t)`, e otimização de `comparar()`.
- **Cache de departamentos (`app/core/departamentos.py`)**: cache em memória invalidado por `mtime`/tamanho do arquivo.
- **Privacidade nos logs (`app/web/server.py`)**: download `/api/logs/arquivo` agora passa por `suporte.redigir_texto()`.
- **Migração v3 → v4 (`app/core/config.py`)**: transparente, idempotente, com backup automático `settings.v3.backup.json` e remoção efetiva da chave obsoleta `headless`.
- **Telemetria >1h (`app/core/telemetria.py`)**: rollup por minuto preservando dados em execuções longas.
- **Fechamento de file handles (`app/core/logging_setup.py`)** e correção completa de `MOTIVOS_FIM` na Web + `TelaExecucao.recarregar()` na GUI.

---

## [6.2.0] — 2026-11-26
- Melhorias da VPS, alta resiliência sob sobrecarga (Retry-After, reconexão suave preservando sessão) e otimização do motor (pré-aquecimento, recorte da tabela no parser).

## [6.1.0] — 2026-09-24
- Auditoria pós-6.0.0, estado parado limpo, configuração inicial guiada (assistente) e quarentena de histórico corrompido.

## [5.1.0] — 2026-09-16
- Interface Web local recomendada (`127.0.0.1`), proteções anti-CSRF/CSP/Host e histórico limpo.
