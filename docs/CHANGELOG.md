# Changelog — SIGAA Sniper

Todas as mudanças notáveis do projeto são documentadas neste arquivo.

## [8.3.1] — 2027-01-01

### 🐛 Correções na interface gráfica
- **Campos numéricos** (Avançado e alarme): letras, campo vazio ou `1,5` abriam um erro em inglês. Agora a vírgula é aceita e, quando o número não serve, a mensagem diz qual campo corrigir.
- **Notificações "Não salvo"** deixava parte das mudanças valendo até fechar o programa. Agora nada muda enquanto houver algo a corrigir.
- O alarme não aceita mais repetições ou duração fora da faixa.

### ✨ Novidade no terminal
- **Repetições e duração do alarme**, que só existiam na Web e na janela (Configurações → Notificações → [3]).

## [8.3.0] — 2026-12-31

### 🐛 Correções no motor
- **Duas alternativas do mesmo grupo**: se a resposta de uma confirmação se perdesse, o programa podia confirmar também a outra turma do grupo (ou passar do limite de matrículas). Agora a dúvida segura as alternativas até o portal mostrar se a primeira valeu.
- **Resposta vazia ou irreconhecível na confirmação** é conferida no portal, em vez de contar como falha e ser tentada de novo.
- **SIGAA instável na hora do login**: uma página vazia ou cortada encerrava a execução como "senha recusada". Agora o programa espera e tenta de novo.
- **Já matriculado**: se o SIGAA diz que você já tem a disciplina, as alternativas do grupo saem da busca.

### 🐛 Correção na interface gráfica
- **"Algo deu errado" ao abrir**: desde a 8.2.0, a janela mostrava um erro (`could not convert string to float`) junto com o aviso legal. Ele não impedia o uso, mas atrapalhava a primeira abertura.

### 🐛 Correções no terminal
- Um texto com colchetes numa mensagem de erro derrubava o painel ao vivo e a tela de eventos.
- Se o painel não puder ser desenhado, a execução continua na tela em linhas de log. Antes o programa voltava ao menu com a busca rodando sem controle.

### ✨ Novidades
- **Linha do tempo da execução** também na interface gráfica e no terminal.
- Testes que fazem o SIGAA simulado falhar ao acaso e conferem o que nunca pode acontecer.

## [8.2.0] — 2026-12-31

### ✨ Novidades
- **Terminal**: assistente de configuração inicial, como na Web e na interface gráfica, e gráficos do histórico por dia e por horário. O painel ao vivo mostra a tendência do último minuto.
- **Interface gráfica**: gráficos do Dashboard ao vivo (tempo de resposta, buscas, vagas, erros e distribuição) e do histórico (vagas e horas por dia, mapa de horários).
- **Resumo periódico**: diz o que mudou desde o último resumo e quais disciplinas estavam com vaga na última leitura.

### 🐛 Correções
- **Refazer a configuração inicial** partia dos valores de fábrica: desligava o webhook e o e-mail e trocava o ritmo das buscas sem avisar. Agora começa com o que já está configurado.
- **Interface gráfica em janela estreita ou com letra maior**: botões como "Enviar teste" e "Exportar CSV" sumiam da tela. As barras passam para a linha de baixo e os textos quebram.
- **Painel do terminal**: as duas últimas disciplinas não apareciam na tabela, e os números do topo eram cortados em janelas comuns. Agora cabe a partir de 80×24 e se ajusta quando a janela muda de tamanho.
- **Tema escuro da interface gráfica** aplicado também a listas, caixas de seleção, abas e barras de rolagem.

## [8.1.0] — 2026-12-31

### ✨ Mesmas funções nos três modos
- **Terminal**: início agendado, endereços do SIGAA (com teste), detalhe do log, volta a uma versão anterior das configurações, disciplinas e preferências dos planos, exportação e importação de planos, benchmarks longos.
- **Interface gráfica**: opções da Interface Web, preferências completas do plano (professores, horários, turmas e turnos).
- **Interface gráfica e terminal**: comparar duas execuções, horários com mais vagas (com um clique para usar como janela diária), exportar as vagas vistas e apagar benchmarks. O terminal também filtra e apaga o histórico.
- **Verificar versão nova ao abrir** passa a funcionar nos três modos; antes só a Web verificava.

### 🐛 Correções
- Na interface gráfica, o motivo de uma falha de rede no catálogo, na Minha Matrícula, nas operações e no calendário não aparecia.
- Caracteres como "²" num campo numérico não causam mais erro.
- A API da Web responde com uma mensagem clara a dados do tipo errado, em vez de "erro interno".
- Removidas da configuração opções que nenhum código usava.

## [8.0.2] — 2026-12-31

### 🐛 Correções
- **Comparar com a v6.2.0** (Desempenho) volta a funcionar na interface gráfica e no terminal; no terminal o erro fechava o programa.
- Um erro inesperado numa opção avisa o usuário e mantém o programa aberto, na interface gráfica e no terminal.
- Envio do ntfy compatível com as próximas versões do HTTPX.

## [8.0.1] — 2026-12-31

### 🐛 Correções
- **Ajuda da interface gráfica**: o guia aparece formatado (títulos, listas, negrito e código), sem os sinais do Markdown.
- **Desempenho** na interface gráfica e no terminal: o uso de CPU é medido antes de aparecer (antes mostrava "None%"), e a janela mede de novo sempre que a tela é aberta.

## [8.0.0] — 2026-12-31

### ✨ Novidades
- **Abre sozinho**: o programa conta 5 segundos e abre a Interface Web (ou a interface gráfica, ou o menu, à sua escolha).
- **Limite de matrículas**, **computador acordado** durante a execução e **aulas no calendário** (`.ics` semanal a partir da Minha Matrícula).
- **Avisos**: vaga aberta não repete a cada busca, horário silencioso, link do SIGAA na mensagem, aviso quando a vaga é ocupada e quando a confirmação fica sem resposta.
- **Comandos no Telegram** (opcional): `/status`, `/vagas`, `/pausar`, `/retomar`, `/parar`, só do chat configurado.

### ⚡ Motor
- **Uma consulta por código + departamento**: turmas da mesma disciplina são lidas na mesma resposta.
- **Ritmo adaptativo**: o intervalo cresce quando o SIGAA fica lento e volta aos poucos.
- **Primeiro login único**: só depois que ele funciona os outros workers entram, para não repetir uma senha errada.
- **Confirmação sem resposta** vira estado *incerto*: o portal é conferido antes de qualquer nova tentativa.
- Detecção de CAPTCHA e de página de manutenção no login, com mensagem clara.
- Padrão mais leve em instalações novas: 8 workers e 0,8 s (era 20 e 0,3 s). Configurações existentes não mudam.

### 🎨 Interfaces
- **Opções únicas** (`OPCOES` em `app/core/esquema.py`): Web, interface gráfica e terminal desenham a mesma lista.
- **Web**: menu agrupado, Configurações em abas com busca, botão Salvar sempre visível, aviso de alterações não salvas, canais desligados recolhidos, abas que deslizam no celular.
- **Interface gráfica**: Configurações e Notificações em abas; confirmação antes de matrícula real.
- **Terminal**: menus por setas, número ou ESC; essencial primeiro; confirmação antes de matrícula real.

### 🐛 Correções
- Dashboard contava avisos normais como erro e repetia a mesma vaga para cada worker.
- Interface gráfica: a tela Execução não recarregava a janela diária; o bloco DRY RUN reaparecia fora do lugar.
- Duas confirmações simultâneas não garantem mais duas alternativas do mesmo grupo nem passam do limite de matrículas.
- Demonstração e DRY RUN apareciam como "matriculado com sucesso" nos eventos recentes.

### 📦 Distribuição e testes
- Executável ~20% menor, sem partes de bibliotecas que o programa nunca usa. Sem UPX.
- Downloads da Interface Web num só caminho (`_download` em `app/web/server.py`).
- Novos testes do motor, das opções, dos avisos, do Telegram, do terminal e do calendário.

---

## [7.1.0] — 2026-12-15

### 🛡️ Correções críticas de segurança transacional e operações acadêmicas
- **Troca de turmas (`app/core/operacoes_academicas.py`)**: corrigido o fluxo onde `_executar_troca_real()` marcava `concluida` após apenas a retirada da origem. Implementada máquina de estados granular (`planejada`, `aguardando_disponibilidade`, `aguardando_validacao`, `aguardando_confirmacao`, `retirada_autorizada`, `retirada_em_andamento`, `retirada_confirmada`, `destino_pendente`, `destino_em_andamento`, `destino_confirmado`, `concluida`, `parcialmente_concluida`, `simulada`, `recusada`, `cancelada`, `erro_seguro`, `incerta`, `conferencia_manual`). Uma troca **nunca** é marcada como `concluida` sem confirmação efetiva da matrícula no destino; quando apenas a retirada ocorreu, o estado é explicitamente `parcialmente_concluida`.
- **Proteção contra condições de corrida e operações incompatíveis**: transições atômicas em SQLite (`BEGIN IMMEDIATE` + `UPDATE ... WHERE id = ? AND estado = ?`) impedem execução dupla por cliques simultâneos, threads, interfaces ou processos diferentes, e bloqueiam operações incompatíveis sobre a mesma disciplina no mesmo período.
- **Revalidação ao vivo e reconciliação segura**: contexto acadêmico revalidado no SIGAA antes de qualquer envio irreversível; `reconciliar_operacao()` exige snapshot real (não-demo), atualizado, do mesmo semestre, mesma conta (`conta_hash`) e não-vazio.
- **Trancamento completo em simulador**: fluxo completo validado em testes simulados (sucesso, recusa, fora do prazo, falha pós-submit), mantendo a execução real protegida e marcada como experimental/não validada no SIGAA real.
- **Isolamento estrito Demo / DRY RUN / Real (`app/core/minha_matricula.py`, `app/core/catalogo.py`)**: matrícula demo isolada em `minha_matricula_demo.json` (nunca sobrescreve `minha_matricula.json`), status explícito `simulada`, `conta_hash` por estudante (impede reuso entre contas), bloqueio de operações reais com snapshot demo e `LimitadorTaxaGlobal` compartilhado entre motor, catálogo e operações acadêmicas.

### ⚡ Otimização SQLite e consolidação acadêmica
- **Regressão SQLite eliminada e revertida (`app/core/historico.py`, `catalogo.py`, `benchmarks.py`)**: diagnóstico com `EXPLAIN QUERY PLAN` e benchmarks no Windows NTFS demonstrou que o modo WAL em conexões curtas adicionava overhead de checkpoint/unmap por leitura (~2×). A migração para `DELETE` + `synchronous=NORMAL` + `temp_store=MEMORY` + índice coberto `idx_leituras_cob(execucao_id, chave, t, vagas)` + remoção de `SELECT *`/`resumo_json` e N+1 em `comparar()` reduziu as 60 leituras analíticas de **73,24 ms (v7.0.0) para 29,27 ms (v7.1.0)** (**-60,0%** vs v7.0.0 e **-39,4%** vs v6.2.0) e as 20 gravações para **56,04 ms** (**-24,9%** vs v6.2.0).
- **Catálogo (`app/core/catalogo.py`)**: resposta válida do SIGAA indicando 0 turmas agora limpa corretamente registros obsoletos daquele `(departamento, período)`, preservando os demais departamentos.
- **Planejador (`app/core/planejador.py`)**: `duplicar_plano()`, cancelamento (`cancel_event`), indicador explícito `exata` vs `truncado`/`motivo_truncamento` e eliminação de busca O(N²) em `pontuar()`.
- **Calendário (`app/core/calendario.py`)**: formatação brasileira compartilhada (`15/03/2027 às 10h`, `15 a 19 de março de 2027`), fuso de Brasília, procedência clara e semestres anteriores marcados como recolhíveis.

### 🎨 UI/UX, Paridade entre Interfaces e Testes
- **Reformulação visual (Web)**: cards da aba **Desempenho** reestruturados em 3 grupos limpos (SIGAA Sniper, Computador, Motor & Armazenamento) sem texto grudado; gráficos SVG reais de **RAM e CPU** corrigidos (`Graficos.serieTempo`); **Calendário Acadêmico** em formato brasileiro com cards de destaque e semestres anteriores recolhidos; zero violações de CSP inline (`style-src 'self'`).
- **Paridade completa Web / GUI Tkinter / Terminal**: `app/gui/screens/v7_telas.py` e `app/terminal/menu.py` atualizados com fluxo completo de Catálogo, Planejamento, Minha Matrícula, Operações Acadêmicas, Calendário e Benchmarks + encerramento limpo de threads.
- **Validação E2E e Benchmarks comparativos**: nova suíte `tests/test_v71_operacoes_e_isolamento.py`, E2E em navegador real (`tests/test_web_e2e_v71.py` via Playwright em 1920×1080, 1366×768, 1280×720 e 480×800), comparativo real de 4 arquiteturas (HTTPX Assíncrono vs HTTP Síncrono vs Playwright vs Selenium) e seção visual de autoria e créditos no `README.md`.

---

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
