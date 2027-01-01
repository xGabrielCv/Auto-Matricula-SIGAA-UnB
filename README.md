# 🤖 SIGAA Sniper 8.0 — Auto-Matrícula SIGAA (UnB)

<p align="center">

**Automação, monitoramento, catálogo, planejamento e gerenciamento de matrícula no SIGAA da UnB**

Interface Web • GUI Tkinter • Terminal • Catálogo Automático • Planejador 105-bit • Minha Matrícula • Operações Transacionais • Desempenho & Benchmarks • DRY RUN

<br>

[![Version](https://img.shields.io/badge/Version-8.3.0-0EA5E9?style=for-the-badge)](docs/CHANGELOG.md)
[![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?style=for-the-badge\&logo=python\&logoColor=white)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows-0078D6?style=for-the-badge\&logo=windows\&logoColor=white)](#-requisitos)
[![Web](https://img.shields.io/badge/Interface%20Web-recomendada-1D4ED8?style=for-the-badge)](#-interface-web)
[![GUI](https://img.shields.io/badge/GUI-Tkinter-FFCA28?style=for-the-badge)](#-três-modos-de-uso)
[![Tests](https://img.shields.io/badge/Tests-379%20passing-2EA44F?style=for-the-badge)](#-testes)
[![License](https://img.shields.io/badge/License-Open%20Source-blue?style=for-the-badge)](#-licença)

</p>

> [!WARNING]
>
> ## ⚠️ Aviso importante — leia antes de utilizar
>
> Este projeto é uma **prova de conceito (PoC) e ferramenta educacional**, desenvolvida para estudo de engenharia de software, automação e integração com aplicações web.
>
> O projeto **não possui vínculo, afiliação, autorização ou endosso da Universidade de Brasília (UnB), do STI ou do SIGAA**.
>
> O uso de automação para acessar sistemas autenticados ou realizar operações acadêmicas pode estar sujeito aos Termos de Uso do SIGAA, às políticas institucionais de segurança e às normas acadêmicas da universidade.
>
> O usuário é **integralmente responsável** por todas as consequências decorrentes da utilização do software, incluindo eventuais bloqueios de conta, falhas de autenticação, solicitações de matrícula inválidas, perda de vagas, interrupções de serviço ou consequências administrativas e acadêmicas.
>
> O uso deve ser **ético e responsável**. Requisições excessivas, concorrência inadequada ou utilização abusiva podem sobrecarregar a infraestrutura do SIGAA e prejudicar outros estudantes.
>
> **Nunca utilize o software para tentar contornar filas, regras, mecanismos de segurança ou limitações impostas pelo sistema.**
>
> Para quem deseja apenas acompanhar a disponibilidade de vagas, o projeto possui um **modo de somente monitoramento**, destinado a separar essa finalidade da execução de matrícula.

---

## 📌 Sobre o projeto

O **SIGAA Sniper** acompanha as turmas que você escolher no SIGAA da UnB e avisa quando surge uma vaga — ou, se você quiser, tenta a matrícula sozinho. Tudo roda **no seu computador**: suas credenciais não vão para nenhum servidor além do próprio SIGAA.

* 🌐 Interface Web local (modo recomendado), 🖥️ interface gráfica e 💻 terminal;
* 🔎 **Catálogo acadêmico automático** (cache SQLite de fontes públicas, busca inteligente, modo offline);
* 🗓️ **Planejamento acadêmico integrado** com otimizador local de grades (bitmask 105-bit, pré/co-requisitos e integração direta ao motor);
* 🎓 **Minha Matrícula** com sincronização real via HTTPX, grade semanal, detecção de conflitos, **aulas no calendário do celular** e **Calendário Acadêmico UnB** (`.ics`);
* 🔄 **Operações acadêmicas transacionais** (troca de turma, retirada com trava única e trancamento **experimental** desabilitado por padrão);
* ⚡ **Desempenho em tempo real & Central de Benchmarks** (medição real processo vs PC e 13 cenários contra SIGAA simulado local);
* 🧭 configuração inicial guiada, 📊 dashboard ao vivo, 🗂️ histórico SQLite WAL, 👀 somente monitoramento, 🧪 DRY RUN, 🔔 notificações e 🩺 diagnóstico mascarado.

---

# 🚀 Uso rápido

```text
1. Baixe o SIGAA-Sniper.zip
2. Extraia numa pasta
3. Dê duplo clique em SIGAA-Sniper.exe
4. Espere 5 segundos: a Interface Web abre sozinha. Aceite o aviso legal
5. Siga a configuração inicial — ela explica cada passo
```

Não é preciso instalar Python nem nenhum outro programa: tudo está dentro do `.exe`.

> [!TIP]
> O programa começa em **somente monitoramento**, com o **DRY RUN** ligado. Quando passar para a matrícula, teste primeiro com o DRY RUN: ele faz todo o caminho, mas **não confirma** a matrícula — assim você vê se as disciplinas e o login estão certos sem risco.

---

# 🧭 Três modos de uso

O programa **abre a Interface Web sozinho** depois de uma contagem de 5 segundos. Aperte qualquer tecla durante a contagem para ir ao menu:

```text
[0] 🌐 Interface Web  ★ RECOMENDADO — abre no navegador
[1] Interface gráfica
[2] Matrícula automática
[3] Somente monitoramento
[4] Configurações
[5] Diagnóstico
[7] 🎓 Demonstração (SIGAA simulado, sem login — para aprender e testar notificações)
[8] 🧭 Catálogo, Planejamento, Minha Matrícula e Benchmarks
[6] Sair
```

| Modo | Como abrir | Para quem |
| --- | --- | --- |
| 🌐 **Interface Web — recomendado** | sozinha, ou opção `[0]` | Uso do dia a dia: visual moderno, dashboard ao vivo, tudo num lugar só |
| 🖥️ **Interface gráfica** | opção `[1]` | Quem prefere uma janela tradicional do Windows |
| ⌨️ **Terminal** | opções `[2]` a `[5]` | Uso só com teclado |

Os três modos usam **as mesmas regras**: as mesmas validações, as mesmas configurações salvas e o mesmo motor. O que você configura em um vale nos outros.

* **O essencial primeiro:** cada tela mostra o que quase todo mundo usa; o resto fica em abas ou em “Mais opções”, e os valores padrão já funcionam.
* **Só com teclado:** no terminal, use **↑ ↓** e **ENTER**, digite o número da opção ou aperte **ESC** para voltar.
* **Prefere outro modo?** Em **Config. Avançadas → Ao abrir o programa**, escolha Interface Web, interface gráfica ou menu, e o tempo da contagem.

---

# 🧩 Configuração inicial guiada

Na primeira vez, um assistente leva você por cada etapa — e **só avança quando a etapa está correta**:

1. **Credenciais** — matrícula, senha, CPF e data de nascimento;
2. **Disciplinas** — código, turma e departamento, com grupo e prioridade opcionais;
3. **Execução** — somente monitoramento, DRY RUN ou matrícula real, e o ritmo das buscas;
4. **Notificações** — como você quer ser avisado;
5. **Painéis** — se o dashboard abre ao iniciar e se a última execução deve ser carregada;
6. **Revisão** — tudo o que foi escolhido, antes de salvar.

Você pode **voltar** a qualquer etapa, **cancelar** ou escolher **“Configurar depois”**. O assistente não reaparece depois de concluído, mas pode ser aberto de novo em **Config. Avançadas → 🧭 Refazer a configuração inicial**, e começa com o que já está configurado. Funciona igual na Web, na interface gráfica e no terminal.

### CPF e data de nascimento

* **CPF**: pode digitar com ou sem pontos (`123.456.789-09` ou `12345678909`). O programa confere a quantidade de dígitos e os dígitos verificadores, e diz exatamente o que está errado.
* **Nascimento**: sempre no formato **DD/MM/AAAA** (ex.: `01/02/2003`). Datas impossíveis (31/02, mês 13, datas no futuro) são recusadas **antes** do login — um dado errado faria o SIGAA recusar cada confirmação.

### Departamentos

Digite o **código** do departamento se já souber, ou clique em **📋 Ver departamentos** para ver a lista completa, pesquisar pelo nome e escolher. A lista só abre quando você pede. No terminal, digite **L** para ver a lista.

### Grupos e prioridade

* **Grupo de alternativas**: turmas no mesmo grupo são “uma ou outra”. Quando uma delas é garantida, as outras saem da busca. Ex.: coloque as turmas 01 e 02 de Cálculo 1 no grupo `calculo`.
* **Prioridade**: **alta** é consultada primeiro em cada rodada; **baixa**, só a cada três rodadas (sobra ritmo para as outras e alivia o SIGAA).

O botão **?** (ou `?` no terminal) ao lado de cada campo explica com exemplos.

---

# ✨ Principais funcionalidades

### 📊 Dashboard

* estado de cada disciplina (buscando, sem vagas, vaga vista, tentando, matriculada…);
* saúde da conexão, com a causa provável e o que fazer;
* gráficos de tempo de resposta, buscas por segundo e vagas ao longo do tempo;
* linha do tempo da execução e cada tentativa de matrícula, passo a passo;
* resumo ao fim de cada execução.

**Parado é parado.** Quando nenhuma execução está em andamento, o dashboard mostra **“⚪ Nenhuma execução em andamento”** e nada nele muda sozinho: nenhum tempo corre, nenhum alerta aparece.

**Última execução.** Por padrão, o programa abre com o dashboard e os logs **limpos** (o histórico continua guardado na tela Histórico). Se preferir ver os dados da última execução ao abrir, ligue **“Carregar dados da última execução ao abrir”** em **Config. Avançadas**. Esses dados aparecem marcados como **“📂 Última execução (recuperada)”** e nunca parecem uma execução ativa.

### 🗂️ Histórico

Cada execução fica gravada no seu computador (sem credenciais): vagas vistas por dia, **em que horários as vagas costumam abrir**, comparação entre duas execuções, relatório imprimível e exportação CSV/JSON. Se o arquivo do histórico for danificado, o programa o separa (`historico.db.corrompido-…`) e começa um novo, sem travar.

### ⏯️ Controle da execução

* **pausar e retomar** sem perder a sessão;
* **término automático** numa data e hora e **janela diária** (horários e dias em que o programa roda);
* **verificação prévia** do login e das disciplinas antes de começar;
* **limite de matrículas**: pare depois de garantir 1, 2 ou quantas quiser;
* **o computador não suspende** enquanto a execução estiver em andamento (a tela pode apagar);
* disciplinas alteradas durante a execução valem na hora;
* **perfis de carga** (Leve, Moderado, Intenso) com a carga estimada no SIGAA. O ritmo **diminui sozinho quando o SIGAA fica lento** e as buscas pausam se ele ficar instável;
* **uma busca por disciplina**: turmas do mesmo código e departamento são lidas na mesma consulta.

### 👀 Somente monitoramento

Acompanha a disponibilidade de vagas **sem executar a matrícula**. Se o seu objetivo é só ser avisado, prefira sempre este modo.

### 🧪 DRY RUN

Executa o fluxo de teste **sem a etapa final de confirmação**. Tem uma segunda proteção independente, para que uma configuração errada não transforme um teste numa operação real. As três interfaces pedem uma confirmação extra antes de iniciar uma matrícula real.

### 🔔 Notificações

Telegram, ntfy, alarme sonoro, notificação do Windows, **Webhook** e **e-mail**. Webhook e e-mail têm um botão **“Como configurar?”**, e há um botão para **testar** o envio.

* **Sem repetição**: você é avisado quando a vaga abre ou aumenta e, se continuar aberta, só de tempos em tempos (5 minutos por padrão).
* **Horário silencioso**: à noite, por exemplo, só passam os avisos de matrícula e de parada da execução.
* **Comandos no Telegram** (opcional): `/status`, `/vagas`, `/pausar`, `/retomar` e `/parar`, aceitos só do seu chat. Nenhum comando inicia uma matrícula.

* **Webhook** (Discord, Slack ou JSON): cole a URL gerada pelo serviço. Ela precisa começar com `https://`.
* **E-mail**: servidor SMTP, porta, segurança (TLS/SSL), usuário, senha, remetente (opcional) e destinatário. No Gmail e no Outlook, use uma **senha de app**, não a senha da conta.

A configuração só é salva depois de conferida. Tokens, URLs de webhook e senhas ficam só na memória — ou, se você marcar para salvar, cifrados com a proteção de dados do Windows. **Nunca** aparecem em logs, no dashboard, em relatórios ou no pacote de suporte.

### 📋 Logs e 🩺 Diagnóstico

* logs com filtros, pesquisa e tradução das mensagens técnicas para linguagem simples;
* diagnóstico em camadas (dependências, configuração, pastas, conexão com o SIGAA);
* **assistente de solução de problemas**: escolha o sintoma e veja a causa provável e o que fazer;
* **pacote de suporte** (.zip) pronto para pedir ajuda — sem senha, CPF, nascimento ou tokens.

### ⚙️ Configuração

Perfis prontos (nunca ligam a matrícula real), **desfazer alterações**, importar/exportar, lista de departamentos atualizada, **modo demonstração** com um SIGAA simulado para aprender sem conta, tema escuro e tamanho do texto.

### 🧰 Recursos experimentais e maturidade

| Categoria | Recursos |
|---|---|
| **Estável** | Motor HTTPX assíncrono, Catálogo SQLite público, Planejador 105-bit (busca exata/aproximada transparente), Minha Matrícula (HTTPX + isolamento Demo/Real por `conta_hash`), Calendário UnB em formato brasileiro + `.ics`, Histórico SQLite otimizado (`idx_leituras_cob`), Notificações, DRY RUN, Modo Somente Monitoramento, Paridade Web / GUI Tkinter / Terminal |
| **Avançada (Ação Irreversível)** | Troca de turma (máquina de estados granular; nunca marca `concluida` sem confirmar o destino — fluxo assistido marca `parcialmente_concluida`) e Retirada de disciplina (trava rígida de checkbox única, `BEGIN IMMEDIATE`, bloqueio de corridas e operações incompatíveis) |
| **Simulado** | Modo Demonstração (isolado em `minha_matricula_demo.json`, nunca autoriza operação real) e Central de Benchmarks (100% contra SIGAA simulado local, zero carga no SIGAA real) |
| **Experimental (Desabilitado por padrão)** | Trancamento de disciplina (fluxo completo validado em simulador, porém execução real ainda não validada contra o SIGAA real da UnB) e experimentos legados da aba Experimental |

---

# 🌐 Interface Web

**Como iniciar:** abra o programa e espere a contagem (ou escolha **`[0]`** no menu). A página abre sozinha, numa janela própria, e pede o aceite do aviso legal.

Se não abrir, o terminal mostra o link completo:

```text
  http://127.0.0.1:8765/?chave=Abc123...
```

Copie o link **inteiro** (com `?chave=`). Para encerrar, use o botão **⏻ Encerrar** na página ou **ENTER** no terminal — as credenciais são apagadas da memória. A janela do terminal precisa continuar aberta enquanto você usa a Web.

* **Funciona só no seu computador**: escuta apenas em `127.0.0.1` e não carrega nada da internet.
* **Porta**: 8765 por padrão; se estiver ocupada, o programa usa outra e avisa. Dá para mudar em **Config. Avançadas → 🌐 Interface Web**.
* **Atalhos**: `Ctrl + K` abre a paleta de ações e `?` mostra todos os atalhos.
* **Segurança**: chave de acesso nova a cada execução, bloqueio de chamadas vindas de outros sites, e a senha nunca é enviada de volta à página.

---

# 🔐 Segurança e privacidade

* 🔒 credenciais ficam **só na memória**, a menos que você escolha salvá-las (cifradas pelo Windows);
* 🧹 logs, diagnósticos e pacote de suporte passam por mascaramento de dados pessoais;
* 🚫 importações que tragam credenciais escondidas são recusadas;
* 📦 a distribuição é verificada antes de ser publicada, sem dados pessoais nem arquivos de uso local.

Detalhes em [`docs/SEGURANCA.md`](docs/SEGURANCA.md).

> [!IMPORTANT]
> Nunca publique senhas, CPF, tokens, cookies ou dados acadêmicos — nem em issues.

---

# ⚖️ Aviso legal

O aviso legal aparece **em toda inicialização**, em qualquer um dos três modos, e exige as **5 confirmações** antes de continuar. Na Interface Web, nenhuma função responde antes do aceite. O aviso trata de: finalidade educacional, ausência de vínculo com a UnB, Termos de Uso, responsabilidade do usuário, uso ético e a opção de menor risco (somente monitoramento).

---

# 🖥️ Executando num Windows novo

**Onde colocar:** extraia o ZIP em qualquer pasta (Área de Trabalho, Documentos, pendrive…). O programa cria `config/`, `data/` e `logs/` ao lado do `.exe`. Ao mudar de pasta, leve **a pasta inteira**, não só o `.exe`.

**Administrador?** Não precisa. Use o duplo clique normal.

**Avisos do Windows (esperados):**

* **“O Windows protegeu o computador” (SmartScreen)** — aparece com qualquer `.exe` novo sem assinatura paga. Clique em **Mais informações → Executar assim mesmo**, só se o arquivo veio do repositório oficial.
* **Firewall** — o programa precisa de internet para falar com o SIGAA. Permita em **Redes privadas**.

**Como saber se está funcionando:** a opção `[5] Diagnóstico` confere dependências, configuração, pastas e conexão.

### Problemas comuns

| Sintoma | Causa provável | Solução |
|---|---|---|
| O Windows Defender apagou o `.exe` | Falso positivo (comum em executáveis PyInstaller sem assinatura paga) | Veja a seção seguinte |
| A janela abre e fecha na hora | Um erro antes do menu | Abra um terminal na pasta e rode `SIGAA-Sniper.exe` para ver a mensagem |
| “Não é possível acessar o SIGAA” | Sem internet, ou o SIGAA está fora do ar | Confira a conexão e tente mais tarde |
| Emojis aparecem como `?` no terminal | Terminal com página de código antiga | Inofensivo |
| A Web pede “Link de acesso necessário” | Endereço aberto sem a chave | Copie o link completo do terminal, com `?chave=` |
| “Interface Web encerrada” | O terminal foi fechado ou recebeu ENTER | Abra o programa de novo |
| As disciplinas “sumiram” | A pasta foi movida sem `config/` e `data/` | Copie a pasta inteira |

> [!NOTE]
> O executável é para **Windows 64-bit**. Em outros sistemas, use o código-fonte com Python.

---

## 🛡️ O Windows Defender apontou o executável como ameaça (falso positivo)

Para funcionar sem Python instalado, o `.exe` empacota o Python e as bibliotecas num único arquivo e os extrai numa pasta temporária a cada execução. Alguns programas maliciosos fazem o mesmo, então o antivírus pode confundir os dois — ainda mais com um arquivo novo e **sem assinatura digital paga**. O projeto **não usa ofuscação, compactação UPX nem nenhuma técnica de evasão**.

**O que fazer:**

1. **Confira a origem**: só continue se o arquivo veio do repositório oficial no GitHub.
2. **Confira a impressão digital**: o ZIP traz `SHA256SUMS.txt`; compare com `certutil -hashfile SIGAA-Sniper.exe SHA256` (a tela **Sobre** também mostra). Para garantia total, gere o `.exe` você mesmo com `tools/build_exe.bat`.
3. **Se confiar no arquivo, crie uma exclusão só para a pasta do programa**: `Segurança do Windows → Proteção contra vírus e ameaças → Gerenciar configurações → Exclusões → Adicionar uma exclusão → Pasta`. **Nunca** exclua pastas amplas (como `C:\` ou Downloads inteira) e nunca desative o Defender.
4. **Se o arquivo já foi removido**, restaure-o em `Histórico de proteção → Ações → Restaurar`.

Para remover a exclusão depois, volte à lista de `Exclusões` e clique em `Remover`. Você também pode reportar o falso positivo à Microsoft em **https://www.microsoft.com/pt-br/wdsi/filesubmission** — isso ajuda outras pessoas.

---

# 💻 Requisitos

**Executável:** Windows 64-bit. Nada mais precisa ser instalado.

**Código-fonte:** Python **3.9 ou superior** e as dependências de `requirements.txt`:

```bash
pip install -r requirements.txt
python main.py
```

Ou simplesmente `run.bat`, que confere o ambiente e instala as dependências quando possível. A interface gráfica usa o Tkinter, que já vem com o Python no Windows.

---

# 🧪 Testes

```bash
pip install -r tools/requirements-dev.txt
python -m pytest
```

São **379 testes automatizados aprovados** (368 na suíte principal e 11 em navegador real), incluindo segurança transacional, concorrência, isolamento Demo/DRY RUN/Real, troca/retirada/trancamento em simulador, migração v6.x→v7.x, catálogo, otimizador de grade, calendário BR, benchmarks, avisos, Telegram, terminal e API Web. Os de navegador (`tests/test_web_e2e*.py`) usam o Playwright e são pulados quando ele não está instalado. Todos os testes usam um **SIGAA simulado**, sem rede real e sem credenciais reais. Os testes de longa duração ficam fora da suíte padrão (`SIGAA_SNIPER_LONGO=<minutos>` e `SIGAA_SNIPER_LONGO_PARADO=<minutos>`).

> [!CAUTION]
> Os testes automatizados **não substituem uma operação real no SIGAA**: login e matrícula com uma conta real e o uso numa janela real de matrícula não fazem parte deles.

---

# 📚 Documentação

| Documento | Conteúdo |
| --- | --- |
| [`docs/GUIA_DE_USO.md`](docs/GUIA_DE_USO.md) | Guia completo de uso |
| [`docs/SEGURANCA.md`](docs/SEGURANCA.md) | Credenciais, DPAPI 64-bit, dados guardados e proteções transacionais |
| [`docs/ARQUITETURA.md`](docs/ARQUITETURA.md) | Arquitetura e maturidade das funcionalidades |
| [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md) | Metodologia de benchmarks, comparativo v6.2.0 / v7.0.0 / v7.1.0 e 4 arquiteturas |
| [`docs/MIGRACAO_6_PARA_7.md`](docs/MIGRACAO_6_PARA_7.md) | Migração transparente de configurações e histórico (6.x → 7.0) |
| [`docs/COMPARATIVO_PROJETOS.md`](docs/COMPARATIVO_PROJETOS.md) | Análise técnica comparativa dos projetos públicos + Followw |
| [`docs/CREDITOS.md`](docs/CREDITOS.md) | Referências conceituais, licenças e créditos |
| [`docs/CHANGELOG.md`](docs/CHANGELOG.md) | Histórico de versões |

`GUIA_DE_USO.md` e `SEGURANCA.md` também aparecem offline na tela **Ajuda** do programa.

---

# 🐛 Problemas, sugestões e contribuições

Sugestões, correções e relatos de problemas são bem-vindos no repositório oficial:

**[GitHub — Auto-Matrícula SIGAA UnB](https://github.com/xGabrielCv/Auto-Matricula-SIGAA-UnB)**

Ao relatar um problema, inclua a versão, o modo usado (Web, GUI ou terminal), a mensagem de erro e os passos para reproduzir. Se puder, anexe o **pacote de suporte** (tela Diagnóstico), que já sai sem dados pessoais.

> [!WARNING]
> Nunca envie senhas, CPF, tokens, cookies ou outros dados pessoais numa issue.

---


# 👥 Autoria, Referências e Créditos

## Desenvolvedor do SIGAA Sniper

<table>
  <tr>
    <td width="1200" align="center">
      <br>
      <a href="https://github.com/xGabrielCv">
        <img src="https://github.com/xGabrielCv.png?size=128" width="100" height="100" alt="@xGabrielCv">
      </a>
      <br><br>
      <a href="https://github.com/xGabrielCv">
        <strong>@xGabrielCv</strong>
      </a>
      <br><br>
      <a href="https://github.com/xGabrielCv/Auto-Matricula-SIGAA-UnB">Auto-Matricula-SIGAA-UnB</a>
      &nbsp;·&nbsp;
      <a href="https://github.com/xGabrielCv/2026-2-Followw">2026-2-Followw</a>
      &nbsp;·&nbsp;
      <a href="https://github.com/xGabrielCv/VagasUnB-Extraordinaria">VagasUnB-Extraordinaria</a>
      <br><br>
    </td>
  </tr>
</table>



## Projetos, referências e agradecimentos

> O **SIGAA Sniper** é um projeto independente desenvolvido por [@xGabrielCv](https://github.com/xGabrielCv), com o objetivo de oferecer uma solução completa, eficiente, segura e acessível para o monitoramento, planejamento, gerenciamento e automação de matrículas acadêmicas no SIGAA.
>
> Ao longo de sua evolução, foram pesquisados, estudados e analisados diversos projetos públicos relacionados ao SIGAA, à matrícula extraordinária, ao monitoramento de vagas e ao planejamento acadêmico, especialmente aqueles desenvolvidos pela comunidade de estudantes da Universidade de Brasília e de outras instituições de ensino.
>
> Esses projetos serviram como **fontes de conhecimento, inspiração, referências técnicas e análise comparativa**, permitindo identificar diferentes abordagens arquiteturais, algoritmos, estratégias de automação, técnicas de otimização, funcionalidades e soluções para problemas semelhantes.
>
> O SIGAA Sniper consolida e aprimora esses aprendizados dentro de uma **arquitetura própria**, com implementações desenvolvidas especificamente para suas necessidades, preservando seus princípios de eficiência, segurança, privacidade, estabilidade e facilidade de utilização.
>
> Os autores e projetos apresentados nesta seção são reconhecidos pelas ideias, soluções e conhecimentos disponibilizados publicamente. Sua inclusão **não implica participação direta no desenvolvimento do SIGAA Sniper, vínculo formal, parceria ou responsabilidade pelo funcionamento desta aplicação**.
>
> As referências foram utilizadas para estudo, consulta, inspiração e comparação técnica, respeitando a autoria e as licenças aplicáveis. Nenhum código de projetos externos sem autorização ou licença compatível foi incorporado, e os repositórios consultados não foram modificados durante esse processo.
>
> **Agradecemos a todos os desenvolvedores que compartilham publicamente seus projetos e conhecimentos**, contribuindo para a evolução das ferramentas acadêmicas e para o fortalecimento da comunidade de desenvolvimento de software.
>
> Informações adicionais sobre as referências, licenças, forks e análises realizadas estão disponíveis em [`docs/CREDITOS.md`](docs/CREDITOS.md) e [`docs/COMPARATIVO_PROJETOS.md`](docs/COMPARATIVO_PROJETOS.md).


**Ecossistema UnB MDS (o Followw nasceu do primeiro):**

<table>
  <tr>
    <td width="600" align="center"><a href="https://github.com/unb-mds"><img src="https://github.com/unb-mds.png?size=96" width="72" height="72" alt="Avatar de @unb-mds"><br><strong>@unb-mds</strong></a><br><a href="https://github.com/unb-mds/2026-2-Followw">2026-2-Followw</a> · <a href="https://github.com/unb-mds/2026-02-TambureteiUnB">2026-02-TambureteiUnB</a> · <a href="https://github.com/unb-mds/2023-2-SuaGradeUnB">2023-2-SuaGradeUnB</a> · <a href="https://github.com/unb-mds/2026-2-Cerradinho-API">2026-2-Cerradinho-API</a> · <a href="https://github.com/unb-mds/2026-2-AgendaUnB">2026-2-AgendaUnB</a> · <a href="https://github.com/unb-mds/2026-2-MonitoraUnB">2026-2-MonitoraUnB</a></td>
    <td width="600" align="center"><a href="https://matriculazy.vercel.app/"><img src="https://github.com/github.png?size=96" width="72" height="72" alt="MatrículaZy"><br><strong>MatrículaZy</strong></a><br><a href="https://matriculazy.vercel.app/">matriculazy.vercel.app</a></td>
  </tr>
</table>

**Repositórios públicos da comunidade consultados e analisados (100, somando os da UnB MDS acima):**

<table>
  <tr>
    <td width="240" align="center"><a href="https://github.com/Mariobsb"><img src="https://github.com/Mariobsb.png?size=96" width="56" height="56" alt="Avatar de Mariobsb"><br><strong>@Mariobsb</strong></a><br><a href="https://github.com/Mariobsb/matricula-unb">matricula-unb</a></td>
    <td width="240" align="center"><a href="https://github.com/leomichalski"><img src="https://github.com/leomichalski.png?size=96" width="56" height="56" alt="Avatar de leomichalski"><br><strong>@leomichalski</strong></a><br><a href="https://github.com/leomichalski/matriculaAA">matriculaAA</a></td>
    <td width="240" align="center"><a href="https://github.com/nicolascoqueiro"><img src="https://github.com/nicolascoqueiro.png?size=96" width="56" height="56" alt="Avatar de nicolascoqueiro"><br><strong>@nicolascoqueiro</strong></a><br><a href="https://github.com/nicolascoqueiro/matexunb">matexunb</a></td>
    <td width="240" align="center"><a href="https://github.com/alc0hen"><img src="https://github.com/alc0hen.png?size=96" width="56" height="56" alt="Avatar de alc0hen"><br><strong>@alc0hen</strong></a><br><a href="https://github.com/alc0hen/boletim_sigaa">boletim_sigaa</a> · <a href="https://github.com/alc0hen/sigaa_api_python">sigaa_api_python</a></td>
    <td width="240" align="center"><a href="https://github.com/MendesLopes"><img src="https://github.com/MendesLopes.png?size=96" width="56" height="56" alt="Avatar de MendesLopes"><br><strong>@MendesLopes</strong></a><br><a href="https://github.com/MendesLopes/sigaa-matricula-unb">sigaa-matricula-unb</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/Fabiovieira05"><img src="https://github.com/Fabiovieira05.png?size=96" width="56" height="56" alt="Avatar de Fabiovieira05"><br><strong>@Fabiovieira05</strong></a><br><a href="https://github.com/Fabiovieira05/BOT-extraordinaria">BOT-extraordinaria</a></td>
    <td width="240" align="center"><a href="https://github.com/PedroDP1804"><img src="https://github.com/PedroDP1804.png?size=96" width="56" height="56" alt="Avatar de PedroDP1804"><br><strong>@PedroDP1804</strong></a><br><a href="https://github.com/PedroDP1804/bruma">bruma</a></td>
    <td width="240" align="center"><a href="https://github.com/gdantas04"><img src="https://github.com/gdantas04.png?size=96" width="56" height="56" alt="Avatar de gdantas04"><br><strong>@gdantas04</strong></a><br><a href="https://github.com/gdantas04/Matricula-Automatica">Matricula-Automatica</a></td>
    <td width="240" align="center"><a href="https://github.com/romuloreisdev"><img src="https://github.com/romuloreisdev.png?size=96" width="56" height="56" alt="Avatar de romuloreisdev"><br><strong>@romuloreisdev</strong></a><br><a href="https://github.com/romuloreisdev/bot-matricula-sigaa">bot-matricula-sigaa</a></td>
    <td width="240" align="center"><a href="https://github.com/angelisa-wang"><img src="https://github.com/angelisa-wang.png?size=96" width="56" height="56" alt="Avatar de angelisa-wang"><br><strong>@angelisa-wang</strong></a><br><a href="https://github.com/angelisa-wang/class-seat-notifier">class-seat-notifier</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/IgorJustino"><img src="https://github.com/IgorJustino.png?size=96" width="56" height="56" alt="Avatar de IgorJustino"><br><strong>@IgorJustino</strong></a><br><a href="https://github.com/IgorJustino/Auto-Matricula-SIGAA-UnB">Auto-Matricula-SIGAA-UnB</a> <sub>(fork)</sub></td>
    <td width="240" align="center"><a href="https://github.com/Johnnywbs"><img src="https://github.com/Johnnywbs.png?size=96" width="56" height="56" alt="Avatar de Johnnywbs"><br><strong>@Johnnywbs</strong></a><br><a href="https://github.com/Johnnywbs/Pega-Materia">Pega-Materia</a></td>
    <td width="240" align="center"><a href="https://github.com/bot-do-jao"><img src="https://github.com/bot-do-jao.png?size=96" width="56" height="56" alt="Avatar de bot-do-jao"><br><strong>@bot-do-jao</strong></a><br><a href="https://github.com/bot-do-jao/bot-sigaa-vigia">bot-sigaa-vigia</a></td>
    <td width="240" align="center"><a href="https://github.com/lgkpba"><img src="https://github.com/lgkpba.png?size=96" width="56" height="56" alt="Avatar de lgkpba"><br><strong>@lgkpba</strong></a><br><a href="https://github.com/lgkpba/bot_sigaa">bot_sigaa</a></td>
    <td width="240" align="center"><a href="https://github.com/Eduardarodriribe"><img src="https://github.com/Eduardarodriribe.png?size=96" width="56" height="56" alt="Avatar de Eduardarodriribe"><br><strong>@Eduardarodriribe</strong></a><br><a href="https://github.com/Eduardarodriribe/sigaa-bot.v2">sigaa-bot.v2</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/Arthur061"><img src="https://github.com/Arthur061.png?size=96" width="56" height="56" alt="Avatar de Arthur061"><br><strong>@Arthur061</strong></a><br><a href="https://github.com/Arthur061/sigaa-bot.v2">sigaa-bot.v2</a></td>
    <td width="240" align="center"><a href="https://github.com/Leanddro13"><img src="https://github.com/Leanddro13.png?size=96" width="56" height="56" alt="Avatar de Leanddro13"><br><strong>@Leanddro13</strong></a><br><a href="https://github.com/Leanddro13/vaga-extraordinaria">vaga-extraordinaria</a></td>
    <td width="240" align="center"><a href="https://github.com/fkandefer"><img src="https://github.com/fkandefer.png?size=96" width="56" height="56" alt="Avatar de fkandefer"><br><strong>@fkandefer</strong></a><br><a href="https://github.com/fkandefer/usos-registration-bot">usos-registration-bot</a></td>
    <td width="240" align="center"><a href="https://github.com/sigaacaiucaiuUFG"><img src="https://github.com/sigaacaiucaiuUFG.png?size=96" width="56" height="56" alt="Avatar de sigaacaiucaiuUFG"><br><strong>@sigaacaiucaiuUFG</strong></a><br><a href="https://github.com/sigaacaiucaiuUFG/SigaaCaiuCaiu">SigaaCaiuCaiu</a></td>
    <td width="240" align="center"><a href="https://github.com/ciriatico"><img src="https://github.com/ciriatico.png?size=96" width="56" height="56" alt="Avatar de ciriatico"><br><strong>@ciriatico</strong></a><br><a href="https://github.com/ciriatico/EasySIGAA">EasySIGAA</a> · <a href="https://github.com/ciriatico/SIGAA-UnB-Scraper">SIGAA-UnB-Scraper</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/CesarL3gal"><img src="https://github.com/CesarL3gal.png?size=96" width="56" height="56" alt="Avatar de CesarL3gal"><br><strong>@CesarL3gal</strong></a><br><a href="https://github.com/CesarL3gal/WebScraping-ChecarVagasSigaa">WebScraping-ChecarVagasSigaa</a></td>
    <td width="240" align="center"><a href="https://github.com/kaioenzo"><img src="https://github.com/kaioenzo.png?size=96" width="56" height="56" alt="Avatar de kaioenzo"><br><strong>@kaioenzo</strong></a><br><a href="https://github.com/kaioenzo/bot-sigaa">bot-sigaa</a></td>
    <td width="240" align="center"><a href="https://github.com/natanalmeida03"><img src="https://github.com/natanalmeida03.png?size=96" width="56" height="56" alt="Avatar de natanalmeida03"><br><strong>@natanalmeida03</strong></a><br><a href="https://github.com/natanalmeida03/bot-sigaa">bot-sigaa</a> <sub>(fork)</sub></td>
    <td width="240" align="center"><a href="https://github.com/arthrbd"><img src="https://github.com/arthrbd.png?size=96" width="56" height="56" alt="Avatar de arthrbd"><br><strong>@arthrbd</strong></a><br><a href="https://github.com/arthrbd/sigaaScript">sigaaScript</a></td>
    <td width="240" align="center"><a href="https://github.com/caefleury"><img src="https://github.com/caefleury.png?size=96" width="56" height="56" alt="Avatar de caefleury"><br><strong>@caefleury</strong></a><br><a href="https://github.com/caefleury/sigaa-web-scraping">sigaa-web-scraping</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/arthurxsz"><img src="https://github.com/arthurxsz.png?size=96" width="56" height="56" alt="Avatar de arthurxsz"><br><strong>@arthurxsz</strong></a><br><a href="https://github.com/arthurxsz/sigaa-me">sigaa-me</a></td>
    <td width="240" align="center"><a href="https://github.com/GeovaneSchmitz"><img src="https://github.com/GeovaneSchmitz.png?size=96" width="56" height="56" alt="Avatar de GeovaneSchmitz"><br><strong>@GeovaneSchmitz</strong></a><br><a href="https://github.com/GeovaneSchmitz/sigaa-api">sigaa-api</a> · <a href="https://github.com/GeovaneSchmitz/SIGAA-telegram-integration">SIGAA-telegram-integration</a></td>
    <td width="240" align="center"><a href="https://github.com/caioalcarria"><img src="https://github.com/caioalcarria.png?size=96" width="56" height="56" alt="Avatar de caioalcarria"><br><strong>@caioalcarria</strong></a><br><a href="https://github.com/caioalcarria/sigaa-ufba-api">sigaa-ufba-api</a></td>
    <td width="240" align="center"><a href="https://github.com/ic-ufba"><img src="https://github.com/ic-ufba.png?size=96" width="56" height="56" alt="Avatar de ic-ufba"><br><strong>@ic-ufba</strong></a><br><a href="https://github.com/ic-ufba/sigaa-ufba-api">sigaa-ufba-api</a> <sub>(fork)</sub></td>
    <td width="240" align="center"><a href="https://github.com/renatobbarros"><img src="https://github.com/renatobbarros.png?size=96" width="56" height="56" alt="Avatar de renatobbarros"><br><strong>@renatobbarros</strong></a><br><a href="https://github.com/renatobbarros/sigaa-api-UFRPE">sigaa-api-UFRPE</a> <sub>(fork)</sub></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/PhyBruno"><img src="https://github.com/PhyBruno.png?size=96" width="56" height="56" alt="Avatar de PhyBruno"><br><strong>@PhyBruno</strong></a><br><a href="https://github.com/PhyBruno/sigaa-api">sigaa-api</a> <sub>(fork)</sub></td>
    <td width="240" align="center"><a href="https://github.com/PucaVaz"><img src="https://github.com/PucaVaz.png?size=96" width="56" height="56" alt="Avatar de PucaVaz"><br><strong>@PucaVaz</strong></a><br><a href="https://github.com/PucaVaz/sigaa-tools">sigaa-tools</a></td>
    <td width="240" align="center"><a href="https://github.com/rubensmatosjr"><img src="https://github.com/rubensmatosjr.png?size=96" width="56" height="56" alt="Avatar de rubensmatosjr"><br><strong>@rubensmatosjr</strong></a><br><a href="https://github.com/rubensmatosjr/sigscraping">sigscraping</a></td>
    <td width="240" align="center"><a href="https://github.com/julioCROS"><img src="https://github.com/julioCROS.png?size=96" width="56" height="56" alt="Avatar de julioCROS"><br><strong>@julioCROS</strong></a><br><a href="https://github.com/julioCROS/Hakki-Extension">Hakki-Extension</a></td>
    <td width="240" align="center"><a href="https://github.com/PedroLarchert"><img src="https://github.com/PedroLarchert.png?size=96" width="56" height="56" alt="Avatar de PedroLarchert"><br><strong>@PedroLarchert</strong></a><br><a href="https://github.com/PedroLarchert/Sigaa-Matricula">Sigaa-Matricula</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/UFRBuild"><img src="https://github.com/UFRBuild.png?size=96" width="56" height="56" alt="Avatar de UFRBuild"><br><strong>@UFRBuild</strong></a><br><a href="https://github.com/UFRBuild/SIGAAGrid">SIGAAGrid</a></td>
    <td width="240" align="center"><a href="https://github.com/sr-bauducco"><img src="https://github.com/sr-bauducco.png?size=96" width="56" height="56" alt="Avatar de sr-bauducco"><br><strong>@sr-bauducco</strong></a><br><a href="https://github.com/sr-bauducco/SigaaWatch">SigaaWatch</a></td>
    <td width="240" align="center"><a href="https://github.com/chances190"><img src="https://github.com/chances190.png?size=96" width="56" height="56" alt="Avatar de chances190"><br><strong>@chances190</strong></a><br><a href="https://github.com/chances190/planner-matricula-cin">planner-matricula-cin</a></td>
    <td width="240" align="center"><a href="https://github.com/IanfvBR"><img src="https://github.com/IanfvBR.png?size=96" width="56" height="56" alt="Avatar de IanfvBR"><br><strong>@IanfvBR</strong></a><br><a href="https://github.com/IanfvBR/SIGAA-sinalizador-de-conflitos">SIGAA-sinalizador-de-conflitos</a></td>
    <td width="240" align="center"><a href="https://github.com/RubsNeto"><img src="https://github.com/RubsNeto.png?size=96" width="56" height="56" alt="Avatar de RubsNeto"><br><strong>@RubsNeto</strong></a><br><a href="https://github.com/RubsNeto/SigaaUI">SigaaUI</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/Kelvin-de-Oliveira"><img src="https://github.com/Kelvin-de-Oliveira.png?size=96" width="56" height="56" alt="Avatar de Kelvin-de-Oliveira"><br><strong>@Kelvin-de-Oliveira</strong></a><br><a href="https://github.com/Kelvin-de-Oliveira/matricula-sigaa-react">matricula-sigaa-react</a></td>
    <td width="240" align="center"><a href="https://github.com/orobsonpurificacao"><img src="https://github.com/orobsonpurificacao.png?size=96" width="56" height="56" alt="Avatar de orobsonpurificacao"><br><strong>@orobsonpurificacao</strong></a><br><a href="https://github.com/orobsonpurificacao/Matricula-Medicina-turma267">Matricula-Medicina-turma267</a></td>
    <td width="240" align="center"><a href="https://github.com/luthierycosta"><img src="https://github.com/luthierycosta.png?size=96" width="56" height="56" alt="Avatar de luthierycosta"><br><strong>@luthierycosta</strong></a><br><a href="https://github.com/luthierycosta/ConsertandoHorariosSIGAA">ConsertandoHorariosSIGAA</a></td>
    <td width="240" align="center"><a href="https://github.com/ernestosrf"><img src="https://github.com/ernestosrf.png?size=96" width="56" height="56" alt="Avatar de ernestosrf"><br><strong>@ernestosrf</strong></a><br><a href="https://github.com/ernestosrf/sigaa-horarios-extension">sigaa-horarios-extension</a></td>
    <td width="240" align="center"><a href="https://github.com/Agso-o"><img src="https://github.com/Agso-o.png?size=96" width="56" height="56" alt="Avatar de Agso-o"><br><strong>@Agso-o</strong></a><br><a href="https://github.com/Agso-o/sigaa-calendar">sigaa-calendar</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/trindadetiago"><img src="https://github.com/trindadetiago.png?size=96" width="56" height="56" alt="Avatar de trindadetiago"><br><strong>@trindadetiago</strong></a><br><a href="https://github.com/trindadetiago/sigaa-caiu">sigaa-caiu</a></td>
    <td width="240" align="center"><a href="https://github.com/m9tzin"><img src="https://github.com/m9tzin.png?size=96" width="56" height="56" alt="Avatar de m9tzin"><br><strong>@m9tzin</strong></a><br><a href="https://github.com/m9tzin/sigaa-caiu-unb">sigaa-caiu-unb</a></td>
    <td width="240" align="center"><a href="https://github.com/gabrielfvale"><img src="https://github.com/gabrielfvale.png?size=96" width="56" height="56" alt="Avatar de gabrielfvale"><br><strong>@gabrielfvale</strong></a><br><a href="https://github.com/gabrielfvale/sigaapi">sigaapi</a></td>
    <td width="240" align="center"><a href="https://github.com/MatheusMach"><img src="https://github.com/MatheusMach.png?size=96" width="56" height="56" alt="Avatar de MatheusMach"><br><strong>@MatheusMach</strong></a><br><a href="https://github.com/MatheusMach/QuantoFalta">QuantoFalta</a></td>
    <td width="240" align="center"><a href="https://github.com/fga-eps-mds"><img src="https://github.com/fga-eps-mds.png?size=96" width="56" height="56" alt="Avatar de fga-eps-mds"><br><strong>@fga-eps-mds</strong></a><br><a href="https://github.com/fga-eps-mds/2021.2-Sigaa-Plus">2021.2-Sigaa-Plus</a> · <a href="https://github.com/fga-eps-mds/2021.2-INDICAA">2021.2-INDICAA</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/acristoffers"><img src="https://github.com/acristoffers.png?size=96" width="56" height="56" alt="Avatar de acristoffers"><br><strong>@acristoffers</strong></a><br><a href="https://github.com/acristoffers/SIGAAGrades">SIGAAGrades</a></td>
    <td width="240" align="center"><a href="https://github.com/andrfranklin"><img src="https://github.com/andrfranklin.png?size=96" width="56" height="56" alt="Avatar de andrfranklin"><br><strong>@andrfranklin</strong></a><br><a href="https://github.com/andrfranklin/sigaa-tasks">sigaa-tasks</a></td>
    <td width="240" align="center"><a href="https://github.com/luisrguerra"><img src="https://github.com/luisrguerra.png?size=96" width="56" height="56" alt="Avatar de luisrguerra"><br><strong>@luisrguerra</strong></a><br><a href="https://github.com/luisrguerra/unb-sigaa-remix">unb-sigaa-remix</a> · <a href="https://github.com/luisrguerra/calculadorahorariossigaaunb">calculadorahorariossigaaunb</a></td>
    <td width="240" align="center"><a href="https://github.com/Laginho"><img src="https://github.com/Laginho.png?size=96" width="56" height="56" alt="Avatar de Laginho"><br><strong>@Laginho</strong></a><br><a href="https://github.com/Laginho/SIGAA-ME">SIGAA-ME</a></td>
    <td width="240" align="center"><a href="https://github.com/alvesmarcos"><img src="https://github.com/alvesmarcos.png?size=96" width="56" height="56" alt="Avatar de alvesmarcos"><br><strong>@alvesmarcos</strong></a><br><a href="https://github.com/alvesmarcos/dados-sigaa-api">dados-sigaa-api</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/dduartee"><img src="https://github.com/dduartee.png?size=96" width="56" height="56" alt="Avatar de dduartee"><br><strong>@dduartee</strong></a><br><a href="https://github.com/dduartee/sigaa-next-client">sigaa-next-client</a></td>
    <td width="240" align="center"><a href="https://github.com/unir-dacc"><img src="https://github.com/unir-dacc.png?size=96" width="56" height="56" alt="Avatar de unir-dacc"><br><strong>@unir-dacc</strong></a><br><a href="https://github.com/unir-dacc/sigaa-mcp">sigaa-mcp</a></td>
    <td width="240" align="center"><a href="https://github.com/joaosnet"><img src="https://github.com/joaosnet.png?size=96" width="56" height="56" alt="Avatar de joaosnet"><br><strong>@joaosnet</strong></a><br><a href="https://github.com/joaosnet/sigaa-ufpa-mcp">sigaa-ufpa-mcp</a></td>
    <td width="240" align="center"><a href="https://github.com/aquario-ufpb"><img src="https://github.com/aquario-ufpb.png?size=96" width="56" height="56" alt="Avatar de aquario-ufpb"><br><strong>@aquario-ufpb</strong></a><br><a href="https://github.com/aquario-ufpb/aquaria-sigaa-grade-scrapping">aquaria-sigaa-grade-scrapping</a></td>
    <td width="240" align="center"><a href="https://github.com/edurodriguesn"><img src="https://github.com/edurodriguesn.png?size=96" width="56" height="56" alt="Avatar de edurodriguesn"><br><strong>@edurodriguesn</strong></a><br><a href="https://github.com/edurodriguesn/gerador-grade-de-horarios-SIGAA">gerador-grade-de-horarios-SIGAA</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/macielti"><img src="https://github.com/macielti.png?size=96" width="56" height="56" alt="Avatar de macielti"><br><strong>@macielti</strong></a><br><a href="https://github.com/macielti/sigaa-cli">sigaa-cli</a></td>
    <td width="240" align="center"><a href="https://github.com/oscarkemuel"><img src="https://github.com/oscarkemuel.png?size=96" width="56" height="56" alt="Avatar de oscarkemuel"><br><strong>@oscarkemuel</strong></a><br><a href="https://github.com/oscarkemuel/sigaa-tasks-bot">sigaa-tasks-bot</a></td>
    <td width="240" align="center"><a href="https://github.com/pablomuro"><img src="https://github.com/pablomuro.png?size=96" width="56" height="56" alt="Avatar de pablomuro"><br><strong>@pablomuro</strong></a><br><a href="https://github.com/pablomuro/sigaa-unb-volta-horario">sigaa-unb-volta-horario</a></td>
    <td width="240" align="center"><a href="https://github.com/JoaoVSouto"><img src="https://github.com/JoaoVSouto.png?size=96" width="56" height="56" alt="Avatar de JoaoVSouto"><br><strong>@JoaoVSouto</strong></a><br><a href="https://github.com/JoaoVSouto/sigaa-subjects-competitions-crawler">sigaa-subjects-competitions-crawler</a></td>
    <td width="240" align="center"><a href="https://github.com/InsideCI"><img src="https://github.com/InsideCI.png?size=96" width="56" height="56" alt="Avatar de InsideCI"><br><strong>@InsideCI</strong></a><br><a href="https://github.com/InsideCI/sus">sus</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/RaoniSilvestre"><img src="https://github.com/RaoniSilvestre.png?size=96" width="56" height="56" alt="Avatar de RaoniSilvestre"><br><strong>@RaoniSilvestre</strong></a><br><a href="https://github.com/RaoniSilvestre/sigaa-scheduler">sigaa-scheduler</a></td>
    <td width="240" align="center"><a href="https://github.com/BuBitt"><img src="https://github.com/BuBitt.png?size=96" width="56" height="56" alt="Avatar de BuBitt"><br><strong>@BuBitt</strong></a><br><a href="https://github.com/BuBitt/ufcg-sigaa-scraper">ufcg-sigaa-scraper</a></td>
    <td width="240" align="center"><a href="https://github.com/Cl0udShifter"><img src="https://github.com/Cl0udShifter.png?size=96" width="56" height="56" alt="Avatar de Cl0udShifter"><br><strong>@Cl0udShifter</strong></a><br><a href="https://github.com/Cl0udShifter/unb-pocket">unb-pocket</a></td>
    <td width="240" align="center"><a href="https://github.com/KelytonSantos"><img src="https://github.com/KelytonSantos.png?size=96" width="56" height="56" alt="Avatar de KelytonSantos"><br><strong>@KelytonSantos</strong></a><br><a href="https://github.com/KelytonSantos/bot_sigaa">bot_sigaa</a></td>
    <td width="240" align="center"><a href="https://github.com/MateusCunha-Dev"><img src="https://github.com/MateusCunha-Dev.png?size=96" width="56" height="56" alt="Avatar de MateusCunha-Dev"><br><strong>@MateusCunha-Dev</strong></a><br><a href="https://github.com/MateusCunha-Dev/sigaa-monitor">sigaa-monitor</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/MauricioAlpa"><img src="https://github.com/MauricioAlpa.png?size=96" width="56" height="56" alt="Avatar de MauricioAlpa"><br><strong>@MauricioAlpa</strong></a><br><a href="https://github.com/MauricioAlpa/GradeUFBA">GradeUFBA</a></td>
    <td width="240" align="center"><a href="https://github.com/SanNull"><img src="https://github.com/SanNull.png?size=96" width="56" height="56" alt="Avatar de SanNull"><br><strong>@SanNull</strong></a><br><a href="https://github.com/SanNull/SIGAA-Scraper-de-Turmas">SIGAA-Scraper-de-Turmas</a></td>
    <td width="240" align="center"><a href="https://github.com/andrewalkermo"><img src="https://github.com/andrewalkermo.png?size=96" width="56" height="56" alt="Avatar de andrewalkermo"><br><strong>@andrewalkermo</strong></a><br><a href="https://github.com/andrewalkermo/SIGAAnsioso">SIGAAnsioso</a></td>
    <td width="240" align="center"><a href="https://github.com/kalebhenrique"><img src="https://github.com/kalebhenrique.png?size=96" width="56" height="56" alt="Avatar de kalebhenrique"><br><strong>@kalebhenrique</strong></a><br><a href="https://github.com/kalebhenrique/sarue-unb">sarue-unb</a></td>
    <td width="240" align="center"><a href="https://github.com/pedroaquinoo"><img src="https://github.com/pedroaquinoo.png?size=96" width="56" height="56" alt="Avatar de pedroaquinoo"><br><strong>@pedroaquinoo</strong></a><br><a href="https://github.com/pedroaquinoo/extramatricula">extramatricula</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/Crianex-Org"><img src="https://github.com/Crianex-Org.png?size=96" width="56" height="56" alt="Avatar de Crianex-Org"><br><strong>@Crianex-Org</strong></a><br><a href="https://github.com/Crianex-Org/NoFluxo">NoFluxo</a></td>
    <td width="240" align="center"><a href="https://github.com/UnB-CIC"><img src="https://github.com/UnB-CIC.png?size=96" width="56" height="56" alt="Avatar de UnB-CIC"><br><strong>@UnB-CIC</strong></a><br><a href="https://github.com/UnB-CIC/MWebCrawler">MWebCrawler</a></td>
    <td width="240" align="center"><a href="https://github.com/tulioac"><img src="https://github.com/tulioac.png?size=96" width="56" height="56" alt="Avatar de tulioac"><br><strong>@tulioac</strong></a><br><a href="https://github.com/tulioac/ScriptMatricula">ScriptMatricula</a></td>
    <td width="240" align="center"><a href="https://github.com/ericbreno"><img src="https://github.com/ericbreno.png?size=96" width="56" height="56" alt="Avatar de ericbreno"><br><strong>@ericbreno</strong></a><br><a href="https://github.com/ericbreno/Ward-matriculas-ufcg">Ward-matriculas-ufcg</a></td>
    <td width="240" align="center"><a href="https://github.com/MateusLG"><img src="https://github.com/MateusLG.png?size=96" width="56" height="56" alt="Avatar de MateusLG"><br><strong>@MateusLG</strong></a><br><a href="https://github.com/MateusLG/turmasunb">turmasunb</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/BrunoHenrique00"><img src="https://github.com/BrunoHenrique00.png?size=96" width="56" height="56" alt="Avatar de BrunoHenrique00"><br><strong>@BrunoHenrique00</strong></a><br><a href="https://github.com/BrunoHenrique00/unb-grade">unb-grade</a></td>
    <td width="240" align="center"><a href="https://github.com/erfnzdeh"><img src="https://github.com/erfnzdeh.png?size=96" width="56" height="56" alt="Avatar de erfnzdeh"><br><strong>@erfnzdeh</strong></a><br><a href="https://github.com/erfnzdeh/my.edu.sharif.edu-sniper">my.edu.sharif.edu-sniper</a></td>
    <td width="240" align="center"><a href="https://github.com/liuruofan1130"><img src="https://github.com/liuruofan1130.png?size=96" width="56" height="56" alt="Avatar de liuruofan1130"><br><strong>@liuruofan1130</strong></a><br><a href="https://github.com/liuruofan1130/ustc_course_registration_bot">ustc_course_registration_bot</a></td>
    <td width="240" align="center"><a href="https://github.com/ice9js"><img src="https://github.com/ice9js.png?size=96" width="56" height="56" alt="Avatar de ice9js"><br><strong>@ice9js</strong></a><br><a href="https://github.com/ice9js/usos-bot">usos-bot</a></td>
    <td width="240" align="center"><a href="https://github.com/Daozhu1007"><img src="https://github.com/Daozhu1007.png?size=96" width="56" height="56" alt="Avatar de Daozhu1007"><br><strong>@Daozhu1007</strong></a><br><a href="https://github.com/Daozhu1007/KeanSeatsCatcher">KeanSeatsCatcher</a></td>
  </tr>
  <tr>
    <td width="240" align="center"><a href="https://github.com/F3uR0n"><img src="https://github.com/F3uR0n.png?size=96" width="56" height="56" alt="Avatar de F3uR0n"><br><strong>@F3uR0n</strong></a><br><a href="https://github.com/F3uR0n/bracu-seat-monitor">bracu-seat-monitor</a></td>
    <td width="240" align="center"><a href="https://github.com/SimronJ"><img src="https://github.com/SimronJ.png?size=96" width="56" height="56" alt="Avatar de SimronJ"><br><strong>@SimronJ</strong></a><br><a href="https://github.com/SimronJ/Cuny-Waitlist-Bot">Cuny-Waitlist-Bot</a></td>
    <td width="240" align="center"><a href="https://github.com/MoritzRenkin"><img src="https://github.com/MoritzRenkin.png?size=96" width="56" height="56" alt="Avatar de MoritzRenkin"><br><strong>@MoritzRenkin</strong></a><br><a href="https://github.com/MoritzRenkin/wu-lpis-automation">wu-lpis-automation</a></td>
    <td width="240" align="center"><a href="https://github.com/nicholaspad"><img src="https://github.com/nicholaspad.png?size=96" width="56" height="56" alt="Avatar de nicholaspad"><br><strong>@nicholaspad</strong></a><br><a href="https://github.com/nicholaspad/seatsteal">seatsteal</a></td>
  </tr>
</table>

---

# 📜 Licença

Consulte o arquivo de licença distribuído com o projeto. Este software é disponibilizado para fins educacionais e de estudo. O uso continua sujeito às regras, termos e políticas dos sistemas acessados.

---

<p align="center">

**SIGAA Sniper 🤖**

*Automação com responsabilidade.*

</p>
