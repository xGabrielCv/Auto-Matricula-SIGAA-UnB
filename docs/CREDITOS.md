# Referências e Créditos — SIGAA Sniper 7.0.0

O SIGAA Sniper é desenvolvido de forma independente em Python com foco ético, local e educacional. A versão **7.0.0** incorporou conceitos e aprendizados obtidos a partir do estudo de nossos próprios projetos e de projetos públicos da comunidade acadêmica:

## Projetos Próprios (Base e Reaproveitamento)
- **Auto-Matrícula SIGAA UnB (SIGAA Sniper)** — `https://github.com/xGabrielCv/Auto-Matricula-SIGAA-UnB`
- **2026-2-Followw** — `https://github.com/xGabrielCv/2026-2-Followw` (derivado de `unb-mds/2026-2-Followw`, com referências de `unb-mds/2026-02-TambureteiUnB`): tabela exata de horários UnB, warm-up público JSF, otimizações de sessão HTTPX, parser DNF de requisitos, modelo multi-plano e base do calendário UnB.
- **VagasUnB-Extraordinaria** — `https://github.com/xGabrielCv/VagasUnB-Extraordinaria`: reuso de `ViewState` público, parser endurecido contra linhas duplicadas e sobreocupação, normalização de códigos e máquina de estados de vagas.
- **Monitorador-Vagas-SIGAA-Unb** — `https://github.com/xGabrielCv/Monitorador-Vagas-SIGAA-Unb`: inspiração para monitoramento público de menor risco.

## Referências Conceituais Externas (Implementação Independente)
> Nenhum código-fonte de projetos sem licença explícita ou sob licença incompatível foi copiado. Apenas conceitos arquiteturais e aprendizados de domínio foram utilizados como referência para implementações 100% próprias.

- **Mário (`Mariobsb/matricula-unb`)**: inspiração conceitual para Minha Matrícula (Atestado de Matrícula), gestão segura de troca/retirada com trava de checkbox única e limiar de irreversibilidade (`incerta`), trancamento fail-closed experimental, parser booleano `E`/`OU`, otimizador com explicação de itens fora e verificação do calendário da SAA/UnB.
- **Leonardo (`leomichalski/matriculaAA`, MIT)**: inspiração arquitetural para desacoplamento orientado a eventos (`BarramentoEventos` local) e separação de responsabilidades entre catálogo/detector/planejador/executor.
- **MatexUnB (`nicolascoqueiro/matexunb`, GPL-3.0)**: referência conceitual de fluxo de catálogo pesquisável integrado à matrícula.
- **Boletim SIGAA (`alc0hen/boletim_sigaa`) & SIGAA Matrícula UnB (`MendesLopes/sigaa-matricula-unb`)**: referências de organização de clientes HTTP e fluxo web de simulação/pré-requisitos.
- **Comunidade SIGAA Open-Source**: `PucaVaz/sigaa-tools` (MIT, offline-first e `.ics`), `caioalcarria/sigaa-ufba-api` (MIT, benchmarks locais), `GeovaneSchmitz/sigaa-api` (MIT), `IanfvBR/SIGAA-sinalizador-de-conflitos` (MIT), `chances190/planner-matricula-cin`, `RubsNeto/SigaaUI` (MIT), `UFRBuild/SIGAAGrid` (MIT).
