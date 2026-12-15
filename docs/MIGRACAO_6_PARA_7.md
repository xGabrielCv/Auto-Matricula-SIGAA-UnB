# Guia de Migração — Versão 6.x para 7.0.0

A atualização do **SIGAA Sniper 6.x** para a **versão 7.0.0** foi projetada para ser **transparente, segura e idempotente**, sem exigir que você reconfigure nada do zero.

## O que é preservado automaticamente
- `config/settings.json`: modo de operação, DRY RUN, workers, intervalos, timeouts, janelas diárias, agendamentos, proteções, alertas, tema e configurações da Interface Web (`host`, `porta`, `modo_aplicativo`, inatividade).
- `config/disciplinas.json`: todas as disciplinas cadastradas, turmas, departamentos, grupos de alternativas, prioridades e professores.
- `config/perfis/` e `config/historico/`: perfis salvos e versões anteriores de configuração.
- `config/notificacoes.secrets.json`: segredos de notificação cifrados com DPAPI do Windows (agora com correção de tipos 64-bit).
- `data/historico.db`: todo o histórico anterior de execuções, leituras de vagas e séries por minuto.

## Como funciona a migração de configuração (`v3 → v4`)
1. Ao abrir a v7.0.0 pela primeira vez sobre uma pasta da v6.x, o programa lê `config/settings.json` (`versao: 3`).
2. **Backup automático**: antes de qualquer gravação, o arquivo original é copiado intacto para `config/settings.v3.backup.json` (sem sobrescrever backups antigos).
3. Chaves obsoletas (como `headless`) são limpas com segurança.
4. As novas seções da v7.0 (`catalogo`, `academico`, `planejador`, `calendario`, `desempenho`) são adicionadas com padrões seguros (ex.: `modo_simulacao_operacoes: true`, `habilitar_trancamento_experimental: false`), mantendo `settings["web"]` inalterado.
5. O arquivo atualizado é gravado de forma atômica (`tmp` → `os.replace`) com `versao: 4`.

## Novos arquivos locais criados sob demanda (nunca enviados à internet)
- `data/catalogo.db` — cache SQLite do catálogo acadêmico.
- `data/minha_matricula.json` — snapshot da última sincronização (com backup `.bak`).
- `data/operacoes_academicas.db` — máquina de estados e auditoria de trocas/retiradas/trancamentos.
- `data/calendario.json` — cache do calendário acadêmico UnB.
- `data/benchmarks.db` — histórico local de benchmarks.
- `config/planos.json` — planos de grade salvos no Planejador.

## Recuperação em caso de falha ou arquivo corrompido
- Se `settings.json` estiver corrompido, o programa volta aos padrões seguros sem travar.
- Se `historico.db` estiver corrompido, é movido para `historico.db.corrompido-<data>` e recriado vazio.
- Se o aplicativo for encerrado abruptamente durante uma operação acadêmica, ela é marcada como `incerta` ao reabrir e **nunca** é reenviada automaticamente.
