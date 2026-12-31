# Comparativo de Projetos Relacionados ao SIGAA — SIGAA Sniper 8.0.0

Este documento consolida a análise técnica independente de **43 repositórios públicos** relacionados ao SIGAA (UnB e outras universidades federais), além dos nossos próprios projetos (**2026-2-Followw**, **VagasUnB-Extraordinaria** e **Monitorador-Vagas-SIGAA-Unb**), realizada antes da implementação da versão **7.0.0** do SIGAA Sniper.

> **Política de Licenciamento e Autoria:** Nenhum código-fonte de projetos sem licença explícita (ex.: `Mariobsb/matricula-unb`, `alc0hen/boletim_sigaa`, `MendesLopes/sigaa-matricula-unb`) ou com licença copyleft incompatível (ex.: `nicolascoqueiro/matexunb` GPL-3.0) foi copiado. Todas as funcionalidades novas do SIGAA Sniper 7.0.0 foram desenvolvidas de forma independente e idiomática para a nossa arquitetura HTTPX assíncrona, respeitando autoria e créditos conceituais.

---

## 1. Projetos Prioritários de Referência

| Projeto | Licença | Stack principal | O que faz | O que já possuímos (v6.2.0) | O que incorporamos (conceitos na v7.0.0) | O que descartamos e por quê |
|---|---|---|---|---|---|---|
| **Mariobsb/matricula-unb** | Sem licença explícita (`NONE`) | Python + Playwright + GUI local + SQLite | Agenda semanal (Atestado de Matrícula), monitor de vagas, troca, retirada, trancamento experimental, otimizador de grade (branch-and-bound), parser booleano de pré-requisitos (`E`/`OU`), calendário SAA/UnB e fluxograma curricular. | Motor HTTPX assíncrono muito mais leve e rápido que Playwright, workers com circuit breaker/token bucket, DRY RUN duplo, 3 interfaces, executável `.exe` maduro e 256+ testes. | **Minha Matrícula** (sincronização real + grade semanal), **Troca de turma** e **Retirada** com trava de 1 checkbox e limiar de irreversibilidade (`INCERTO`), **Trancamento** estritamente experimental/fail-closed, **parser booleano `E`/`OU`** de pré-requisitos, **calendário SAA/UnB** com revisão manual (`conferido`), e **otimizador de grade** com explicação de disciplinas fora. | **Playwright/Chromium** como motor principal (alto consumo de RAM, `.exe` frágil); fluxograma completo de todos os cursos (escopo do Followw). |
| **leomichalski/matriculaAA** | `MIT` | Django + PostgreSQL + Kafka + Docker + Kubernetes + PyAutoGUI | Arquitetura orientada a eventos separando detector de vagas e executor de matrículas para múltiplos alunos via tópicos Kafka e banco centralizado. | Separação de responsabilidades em camadas (`app/core/`, `app/dashboard/`, `app/notifications/`), proteção contra sobrecarga e execução local segura. | **Desacoplamento por eventos locais (`BarramentoEventos`)** com deduplicação, separação lógica entre **Catálogo / Detector / Planejador / Validador / Executor / Telemetria**, controle persistente de tarefas e reconciliação de estados. | **Django, PostgreSQL, Kafka, Docker, Kubernetes, PyAutoGUI e centralização multiusuário de credenciais** — violariam a simplicidade de uso local e os princípios de privacidade do SIGAA Sniper. |
| **nicolascoqueiro/matexunb** | `GPL-3.0` | Python + Flask + Selenium | Catálogo ao vivo de turmas do portal público do SIGAA UnB (`listar.jsf`), filtros por departamento/semestre/busca e seleção em interface web. | Interface web local sem dependências externas, motor HTTP direto, departamentos UnB. | **Catálogo acadêmico pesquisável** integrado à UI com seleção múltipla e adição direta ao monitoramento/planejamento (porém implementado via **HTTPX puro**, não Selenium). | **Selenium headless** para scraping (lento e pesado) e código GPL-3.0. |
| **alc0hen/boletim_sigaa** | Sem licença explícita (`NONE`) | Python + HTTP + HTML parser + cache | Cliente HTTP modular para SIGAA com separação de sessão, parsers de matrícula/horário e gateway. | Cliente HTTPX assíncrono, parser híbrido com recorte de tabela, gerenciamento de sessão. | **Camada de sessão HTTP reutilizável (`SigaaSession`)** separando autenticação CAS/JSF do motor de monitoramento para atender Minha Matrícula e operações acadêmicas. | Recursos de boletim/notas/avaliações que fogem do foco de matrícula (cobertos pelo Followw). |
| **MendesLopes/sigaa-matricula-unb** | Sem licença explícita (`NONE`) | Flask + Playwright + SSE | Interface web com fluxo de simulação, grade de computação e streaming de logs. | Interface Web com logs humanos, modo demonstração e DRY RUN. | Ideia de **simulação integrada ao planejamento** e feedback claro de elegibilidade por pré-requisitos antes da execução. | Currículo hardcoded de 1 curso, Playwright e chave Flask estática. |

> **Nota sobre colaboração (`Mariobsb/matricula-unb/issues/1`):** A issue #1 registra uma proposta aberta de diálogo entre os autores, sem autorização formal para cópia de código. Por isso, nenhum trecho de código de `Mariobsb/matricula-unb` foi copiado.

---

## 2. Reaproveitamento dos Nossos Próprios Projetos

| Projeto próprio | O que reaproveitamos na v7.0.0 | O que NÃO incorporamos (regra de especialização) |
|---|---|---|
| **2026-2-Followw** (`xGabrielCv/2026-2-Followw`) | Tabela oficial de horários da UnB (`M1–M5`, `T1–T6`, `N1–N4` + merge de 5 min entre `M5/T1` e `T6/N1`); fluxo público `PublicSession` com warm-up obrigatório em `/sigaa/public/home.jsf`; helpers JSF (`ViewState`, `jscook_action`, `build_submit`); parser DNF de pré-requisitos, co-requisitos e equivalências; otimizações de login CAS (`SSLContext` compartilhado, keep-alive); modelo de múltiplos planos de grade (`Plano A/B/C`), heurística MRV + pesos de otimização (aprimorado com **bitmask de 105 bits** em Python); e calendário acadêmico base da UnB (`2025.4` a `2027.2`). | RU, comunidade acadêmica, fórum, estágios, carteirinha do RU, notas do PAS, simulador de faltas, materiais/Aprender3, administração comunitária, Redis/Postgres. |
| **VagasUnB-Extraordinaria** (`xGabrielCv/VagasUnB-Extraordinaria`) | Reuso de `ViewState` na resposta do `POST /sigaa/public/turmas/listar.jsf` (reduz requisições pela metade); tratamento defensivo de linhas duplicadas/placeholder e `ocupadas > ofertadas`; normalização de códigos de disciplina sem zeros à esquerda (`CIC4` → `CIC0004`); máquina de estados de transição de vagas (`UNKNOWN` / `NO_VACANCY` / `AVAILABLE`); e verificação de janelas em horário de Brasília. | Postgres advisory locks, outbox multi-tenant, loteria `md5`, debounce de 10s no modo sniper ativo (mantido apenas opcional no catálogo/monitoramento) e varredura sequencial dos 211 departamentos. |
| **Monitorador-Vagas-SIGAA-Unb** (`xGabrielCv/Monitorador-Vagas-SIGAA-Unb`) | Conceito de monitoramento público sem login (menor risco), busca alternativa por docente e controle de repetição de alertas. | Selenium/Chrome (substituído por HTTPX direto). |

---

## 3. Demais Repositórios Analisados (Mapeamento de Forks e Riscos)

### 3.1. Outros Projetos de Automatrícula (14 repositórios)
- **Forks / derivados identificados (evitando contagem duplicada):**
  - `IgorJustino/Auto-Matricula-SIGAA-UnB` → fork de uma versão anterior do próprio **SIGAA Sniper**.
  - `RafaBonach/bot-matricula-sigaa` → fork de `romuloreisdev/bot-matricula-sigaa` (ambos baseados em `MatriculArth.py` + Selenium, mesma base de `bot-do-jao/bot-sigaa-vigia`).
  - `marcusmartinss/vaga-extraordinaria` e `yanrdgs-dev/vaga-extraordinaria` → forks em cadeia de `Leanddro13/vaga-extraordinaria`.
  - `Arthur061/sigaa-bot.v2` e `Eduardarodriribe/sigaa-bot.v2` → implementações irmãs em Node.js (`bot.js`).
- **Demais independentes:** `Fabiovieira05/BOT-extraordinaria`, `PedroDP1804/bruma`, `gdantas04/Matricula-Automatica`, `Johnnywbs/Pega-Materia`, `lgkpba/bot_sigaa`.
- **Avaliação:** Praticamente todos são scripts single-file com Selenium/Playwright ou Puppeteer, sem circuit breaker, sem DRY RUN de dupla trava, sem mascaramento de credenciais/logs, sem testes automatizados e sem empacotamento standalone. **Nenhum recurso ausente no SIGAA Sniper 6.2.0 justificou adoção**, e diversas práticas (loops agressivos sem backoff e senhas em `.env`/config em texto puro) foram descartadas por risco de bloqueio de conta e sobrecarga ao SIGAA.

### 3.2. Projetos de Monitoramento e Integração (15 repositórios)
- **Forks identificados:**
  - `natanalmeida03/bot-sigaa` → fork de `kaioenzo/bot-sigaa`.
  - `ic-ufba/sigaa-ufba-api` → fork de `caioalcarria/sigaa-ufba-api` (`MIT`).
  - `renatobbarros/sigaa-api-UFRPE` e `PhyBruno/sigaa-api` → forks de `GeovaneSchmitz/sigaa-api` (`MIT`, TypeScript).
- **Destaques conceituais úteis:**
  - `PucaVaz/sigaa-tools` (`MIT`, UFPB): arquitetura offline-first em SQLite local, exportação de horários para `.ics`, distinção rígida entre `"no_changes"` e `"failed"` (nunca tratar falha de parse como lista vazia). **Risco descartado:** resolução automática de desafio ALTCHA/CAPTCHA (proibida pela política ética e de segurança do SIGAA Sniper).
  - `caioalcarria/sigaa-ufba-api` (`MIT`, UFBA): foco em leitura limpa, `SECURITY.md` e benchmarks locais dedicados (`bench/`).
  - `ciriatico/EasySIGAA`, `CesarL3gal/WebScraping-ChecarVagasSigaa`, `arthrbd/sigaaScript`, `caefleury/sigaa-web-scraping`, `arthurxsz/sigaa-me`, `rubensmatosjr/sigscraping`, `julioCROS/Hakki-Extension`: referência complementar de scraping público e UX de docentes.

### 3.3. Planejamento Acadêmico e Referências Complementares (9 projetos)
- **Fork identificado:** `RecodeJr/SIGAAGrid` → fork de `UFRBuild/SIGAAGrid` (`MIT`).
- **Referências relevantes:**
  - `chances190/planner-matricula-cin` (Python): planejamento estruturado com testes automatizados e modelagem clara de restrições.
  - `IanfvBR/SIGAA-sinalizador-de-conflitos` (`MIT`): sinalização visual imediata de choque de horários na seleção de turmas.
  - `RubsNeto/SigaaUI` (`MIT`), `PedroLarchert/Sigaa-Matricula` (`MIT`), `Kelvin-de-Oliveira/matricula-sigaa-react`, `orobsonpurificacao/Matricula-Medicina-turma267`, `matriculazy.vercel.app`: referências de UX para grade semanal, contraste visual e visualização de conflitos.

---

## 4. Síntese: O que a Versão 7.0.0 Entrega

1. **Preserva 100%** do diferencial técnico do SIGAA Sniper (HTTPX assíncrono, connection pooling, parser híbrido, workers + supervisor, circuit breaker, token bucket, Retry-After, DRY RUN duplo, DPAPI, 3 interfaces, `.exe` standalone).
2. **Corrige vulnerabilidades e gargalos** identificados na auditoria interna (DPAPI 64-bit, graceful shutdown mid-enrollment, SQLite WAL + locks de leitura, cache de departamentos, thread-safety de snapshots, leak de handlers).
3. **Adiciona as lacunas reais reveladas pela pesquisa:** Catálogo acadêmico automático com cache SQLite, Minha Matrícula com grade semanal, Planejador com otimizador bitmask 105-bit integrado ao motor, Calendário Acadêmico UnB com `.ics`, Operações Acadêmicas transacionais (Troca/Retirada + Trancamento experimental fail-closed), Barramento de Eventos interno e Central de Desempenho & Benchmarks verificáveis.

---

## 5. Pesquisa da versão 8.0

Foram revistos os repositórios das seções anteriores e incluídos outros **56** (lista em [`CREDITOS.md`](CREDITOS.md)). Só ideias foram aproveitadas; todo o código é próprio.

| Tema | Projetos que tratam do assunto | O que a 8.0 faz |
|---|---|---|
| Aulas e prazos no calendário | `Agso-o/sigaa-calendar`, `PucaVaz/sigaa-tools` | Aulas da Minha Matrícula em `.ics` semanal |
| Acompanhar pelo Telegram | `GeovaneSchmitz/SIGAA-telegram-integration`, `oscarkemuel/sigaa-tasks-bot`, `andrewalkermo/SIGAAnsioso` | Comandos de consulta, pausa e parada, só do chat configurado |
| SIGAA fora do ar | `trindadetiago/sigaa-caiu`, `m9tzin/sigaa-caiu-unb` | Detecção de manutenção e ritmo que diminui sozinho |
| Avisar só o que mudou | `nicholaspad/seatsteal`, `F3uR0n/bracu-seat-monitor`, `Daozhu1007/KeanSeatsCatcher` | Aviso ao abrir, aumentar ou fechar a vaga, com repetição opcional |
| Horários legíveis | `luthierycosta/ConsertandoHorariosSIGAA`, `ernestosrf/sigaa-horarios-extension`, `pablomuro/sigaa-unb-volta-horario` | Já existia (`horarios.py`); mantido |

**Descartado:** resolver CAPTCHA, trocar de IP, disparar várias contas e guardar senha em texto puro.
