# Process Definition Document (PDD) — Automação de Contas a Pagar (ContaFacil BPO)

## 1. Matriz de Viabilidade de Automação

A tabela abaixo avalia cada etapa do processo financeiro da ContaFacil BPO sob os cinco critérios de viabilidade técnica e operacional:

| Etapa | Regras Claras | Dados Estruturados | Volume | Repetição | Estabilidade do Sistema | Decisão | Justificativa |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- | :--- |
| **`lote`** | Alta | Alta (CSV / XLSX locais) | Alto | Alta | Alta (arquivos locais) | **Automatizar** | Diferente de interfaces gráficas ou APIs externas, ler CSV/XLSX local tem estabilidade máxima e regras matemáticas determinísticas (DV de CNPJ e alçadas). |
| **`desktop`** | Alta | Alta (CSV validado) | Médio/Alto | Alta | Média/Baixa (UI Tkinter legada) | **Automatizar (RPA UI)** | O ERP antigo não possui API para lotes e depende de foco de janela e ordem fixa de TAB; mesmo com estabilidade visual menor que um CSV, o ganho em horas manuais justifica a automação com evidências de tela. |
| **`portal`** | Alta | Alta (HTML / JS paginado) | Médio | Alta | Média (Web dinâmica com iframe e popup) | **Automatizar (Parcial)** | A extração e a aprovação até a alçada seguem regras fixas (`CC-100` a `CC-500`), mas a página exige sincronização explícita (`WebDriverWait`) devido ao carregamento via JavaScript e `iframe`. |
| **`catalogo`** | Alta | Alta (HTML semântico) | Médio | Média | Alta (HTTP GET estático) | **Automatizar** | Estrutura previsível de cards HTML, estável para extração via HTTP desde que respeitadas as diretrizes de `/robots.txt` e `Crawl-delay`. |
| **`faturas`** | Média/Alta | Semi-estruturada (3 leiautes PDF) | Alto | Alta | Alta (leitura local + API REST) | **Automatizar com Exceções** | PDFs possuem estrutura variável (3 leiautes distintos, incluindo estrangeiro), mas expressões regulares cobrem os padrões conhecidos e desviam exceções para humanos. |
| **`erp`** | Alta | Alta (JSON REST) | Médio/Alto | Alta | **Baixa** (API instável, retorna HTTP 503) | **Automatizar com Resiliência** | Ao contrário da leitura local de arquivos, a API do ERP apresenta falhas intermitentes (`503`) propositais; a automação só é viável com fila produtor-consumidor e *retry* exponencial. |
| **`email`** | Alta | Alta (Planilhas / CSVs) | Baixo | Recorrente | Alta (Servidor SMTP) | **Automatizar** | Consolidação padronizada ao final de cada ciclo, eliminando esquecimentos e erros na montagem manual de relatórios gerenciais. |

---

## 2. Mapeamento AS-IS e TO-BE

### 2.1 Fluxo AS-IS (Processo Manual Atual)
1. **Digitação no ERP antigo:** O analista de Contas a Pagar abre as planilhas/CSVs de lotes, confere manualmente CNPJs e limites e digita cada pagamento campo a campo na tela do ERP legado.
2. **Aprovação no Portal Web:** O analista faz login no Portal de Fornecedores, navega página por página, abre cada fatura pendente, escolhe o centro de custo, escreve a justificativa, confirma o alerta e copia o protocolo gerado.
3. **Extração de PDFs para planilhas:** O analista abre cada arquivo PDF de fatura, identifica o leiaute, consulta cotações de moedas estrangeiras (USD/EUR), calcula a conversão para BRL, digita os dados numa planilha Excel e cadastra o lançamento no ERP.
4. **Comunicação ao gestor:** Ao final do ciclo, o analista consolida os totais manualmente e redige um e-mail para o gestor financeiro anexando a planilha de faturas.

### 2.2 Fluxo TO-BE (Processo Automatizado)
1. **Orquestração (`tudo`):** O robô executa em sequência controlada as etapas `lote` -> `catalogo` -> `faturas` -> `erp` -> `portal` -> `email`.
   * **`lote`:** Sanitiza os CSVs de entrada, valida dígitos verificadores de CNPJ, cruza categorias em `fornecedores.xlsx` e gera `lote_resultado.csv`.
   * **`catalogo`:** Lê `/robots.txt`, respeita o `Crawl-delay` e coleta preços regulares e promocionais gerando `catalogo.csv`.
   * **`faturas`:** Extrai campos dos PDFs via Regex, consulta cotações `USD-BRL` e `EUR-BRL` em paralelo (`asyncio`), cruza fornecedores e gera `relatorio_faturas.xlsx` (com abas `faturas`, `pendencias`, `resumo_fornecedor` e `anomalias`).
   * **`erp`:** Enfileira as faturas válidas (`queue.Queue`) e dispara *workers* paralelos com *retry* exponencial para enviar ao endpoint `/api/erp/lancamentos`, salvando `lancamentos_erp.csv` e `estado.json`.
   * **`portal`:** Autentica via Selenium, extrai todas as pendências (`portal_pendencias.csv`), aprova faturas com `valor <= LIMITE_ALCADA` (preenchendo centro de custo e `iframe` de observação, confirmando o alerta e lendo o protocolo na nova aba) e grava `portal_aprovacoes.csv`.
   * **`email`:** Lê os resultados consolidados e dispara o resumo por SMTP com `relatorio_faturas.xlsx` anexado.
2. **Etapa Desktop (`desktop`):** Executada quando a janela do ERP Legado está aberta; lê os registros `APROVADO` de `lote_resultado.csv`, digita via PyAutoGUI e salva capturas de tela antes e depois dos lançamentos.
3. **Intervenção Humana Posterior:** Após a execução do robô, o analista financeiro atua exclusivamente nas exceções separadas nos arquivos de saída:
   * Revisa pagamentos marcados como `AUDITORIA` e `REJEITADO_CADASTRO` em `lote_resultado.csv`.
   * Analisa e aprova manualmente no portal as faturas acima da alçada (`AGUARDANDO_HUMANO` em `portal_aprovacoes.csv`).
   * Corrige/cadastra os documentos listados nas abas `pendencias` e `anomalias` de `relatorio_faturas.xlsx`.

---

## 3. Regras de Negócio e Exceções

### 3.1 O que o robô decide sozinho
* **Normalização e Validação Matemática:** Limpeza de espaços e símbolos monetários, validação dos dois dígitos verificadores do CNPJ e conversão de datas para `dd/mm/aaaa`.
* **Bloqueio de Lote por Erro Crítico (`ERRO_CRITICO`):** Se uma linha tiver valor vazio, não numérico ou `<= 0`, o robô interrompe imediatamente aquele lote (`break`), marca as linhas seguintes como `NAO_PROCESSADO` e prossegue para o próximo arquivo de lote.
* **Lançamento Automático de Lotes (`APROVADO`):** Pagamentos com CNPJ válido e valor dentro dos limites (`<= LIMITE_ALCADA` e, para `Marketing`, `<= LIMITE_MARKETING`) são aprovados e lançados no ERP desktop.
* **Aprovação Automática no Portal (`APROVADA`):** Faturas com `valor <= LIMITE_ALCADA` são aprovadas automaticamente no centro de custo vinculado à categoria (`Tecnologia` -> `CC-100`, `Limpeza` -> `CC-200`, `Logistica` -> `CC-300`, `Escritorio` -> `CC-400`, `Marketing` -> `CC-500`).
* **Conversão Cambial e Preço Efetivo:** Faturas em `USD` ou `EUR` são convertidas usando o campo `bid` da API de cotação; itens do catálogo priorizam o preço promocional quando existir.

### 3.2 O que o robô devolve para análise humana
* **`AUDITORIA` (`lote_resultado.csv`):** Pagamentos válidos que excedem `LIMITE_ALCADA` (padrão `10000.00`) ou pagamentos de `Marketing` que excedem `LIMITE_MARKETING` (padrão `5000.00`).
* **`REJEITADO_CADASTRO` (`lote_resultado.csv`):** Pagamentos cujo CNPJ não possui 14 dígitos válidos ou falha no cálculo dos dígitos verificadores.
* **`AGUARDANDO_HUMANO` (`portal_aprovacoes.csv`):** Faturas pendentes no portal com valor superior a `LIMITE_ALCADA`.
* **Aba `pendencias` (`relatorio_faturas.xlsx`):** PDFs que não abrem (`ARQUIVO_ILEGIVEL`), sem algum dado obrigatório (`CAMPO_AUSENTE:<campo>`) ou de fornecedor inexistente na planilha mestre (`FORNECEDOR_NAO_CADASTRADO`).
* **Aba `anomalias` (`relatorio_faturas.xlsx`):** Faturas lidas com sucesso, mas que apresentam alerta de controle: `NUMERO_DUPLICADO`, `VENCIMENTO_ANTES_EMISSAO` ou `VALOR_ACIMA_ALCADA`.

---

## 4. Sistemas, Credenciais e Entradas/Saídas

Nenhuma credencial fica armazenada no código-fonte ou neste documento; todas são carregadas de variáveis de ambiente configuradas em `.env`.

| Etapa | Sistema-Alvo | Variáveis de Credencial / Config | Entradas | Saídas |
| :--- | :--- | :--- | :--- | :--- |
| **`lote`** | Arquivos Locais | `LIMITE_ALCADA`, `LIMITE_MARKETING` | `dados/lotes/lote_0{1,2,3}.csv`, `dados/fornecedores.xlsx` | `robo/saida/lote_resultado.csv` |
| **`desktop`** | ERP Legado Desktop (Tkinter) | N/A (Janela local ativa) | `robo/saida/lote_resultado.csv` | Lançamentos no ERP + `robo/saida/evidencias/*.png` |
| **`catalogo`** | Catálogo Web (`CATALOGO_URL`) | `BOT_NAME`, `SEU_RA` (no `User-Agent`) | `http://localhost:8000/catalogo/` e `/robots.txt` | `robo/saida/catalogo.csv` |
| **`faturas`** | API de Cotação (`API_COTACAO_URL`) | `LIMITE_ALCADA`, `TIMEOUT_SEGUNDOS` | `dados/faturas/*.pdf`, `dados/fornecedores.xlsx`, `/api/cotacao/{USD,EUR}-BRL` | `robo/saida/relatorio_faturas.xlsx` |
| **`erp`** | API do ERP (`API_ERP_URL`) | `API_ERP_TOKEN` (Bearer), `MAX_RETRIES` | `robo/saida/relatorio_faturas.xlsx` (aba `faturas`) | `robo/saida/lancamentos_erp.csv`, `robo/estado/estado.json` |
| **`portal`** | Portal Web (`PORTAL_URL`) | `PORTAL_USER`, `PORTAL_PASS`, `LIMITE_ALCADA`, `SEU_RA` | `http://localhost:8000/portal/login.html` | `robo/saida/portal_pendencias.csv`, `robo/saida/portal_aprovacoes.csv`, `robo/estado/estado.json` |
| **`email`** | Servidor SMTP (`SMTP_HOST:SMTP_PORT`) | `SMTP_USER`, `SMTP_PASS`, `SMTP_USE_TLS`, `EMAIL_REMETENTE`, `EMAIL_DESTINATARIO` | `lote_resultado.csv`, `relatorio_faturas.xlsx`, `lancamentos_erp.csv`, `portal_aprovacoes.csv`, `catalogo.csv` | E-mail enviado ao destinatário com `relatorio_faturas.xlsx` anexado |

---

## 5. Controles, Riscos e Divergência de Estado

### 5.1 Limite de Alçada
Os valores de `LIMITE_ALCADA` (padrão `10000.00`) e `LIMITE_MARKETING` (padrão `5000.00`) são definidos pela **Gestão Financeira / Controladoria** da ContaFacil BPO e configurados no arquivo `.env` do ambiente de produção (nunca fixos no código-fonte). Isso garante que a regra de negócio possa ser ajustada pela gestão sem alteração de software.

### 5.2 Segregação de Funções (SoD — *Segregation of Duties*)
* **O robô que lança também aprova?** **Sim.** No desenho atual, o mesmo robô (`ContaFacilBot`) realiza tanto o lançamento de pagamentos/faturas no ERP (`desktop` e `erp`) quanto a aprovação de faturas dentro da alçada no Portal de Fornecedores (`portal`).
* **Qual é o risco?** Essa concentração quebra o **princípio dos quatro olhos** (dupla checagem). Se houver erro na parametrizacão da alçada, manipulação de arquivos de entrada ou vazamento das credenciais do robô, uma única identidade automatizada consegue registrar e autorizar desembolsos financeiros sem revisão independente, gerando impacto financeiro imediato antes que qualquer humano perceba.
* **Recomendações à ContaFacil BPO:**
  1. **Separar identidades e credenciais:** Criar contas de serviço distintas — uma credencial restrita apenas à inclusão operacional no ERP (`API_ERP_TOKEN`) e outro usuário exclusivo para aprovação no portal (`PORTAL_USER`), impedindo que quem lança seja o mesmo agente que aprova.
  2. **Alçada conservadora e exceções obrigatórias:** Manter `LIMITE_ALCADA` restrito a despesas recorrentes de baixo risco e exigir aprovação humana obrigatória para fornecedores recém-cadastrados ou categorias críticas.
  3. **Auditoria periódica:** Cruzar mensalmente os logs do robô (`robo.log`) e os protocolos gerados (`RA`) com os extratos bancários e relatórios do ERP.

### 5.3 Duplicidade entre Execuções e Interrupção no Meio
* **Persistência atômica item a item:** A cada fatura lançada na API do ERP ou aprovada no portal, o robô atualiza imediatamente o arquivo `robo/estado/estado.json` (via arquivo temporário e troca atômica).
* **Retomada após interrupção (`Ctrl+C` ou queda de rede):** Se o robô parar no meio da execução e for reiniciado, ele lê o `estado.json` antes de cada requisição. As faturas já concluídas no ERP são gravadas no CSV como `JA_LANCADO` com `tentativas = 0` (sem novo `POST`), e as faturas já aprovadas no portal mantêm o `centro_custo` e o `protocolo` anteriores sem repetir a operação web.
* **Proteção via HTTP `409 Conflict`:** Caso o robô seja interrompido exatamente após o servidor processar o `POST`, mas milissegundos antes de salvar o `estado.json`, na retomada ele reenviará a fatura. A API do ERP responderá `409` (recurso já existente), que o robô interpreta como sucesso idempotente (`JA_LANCADO`), atualizando o `estado.json` sem duplicar o lançamento.

### 5.4 Divergência entre `estado.json` e o Sistema-Alvo
* **O que acontece:** Se o `estado.json` registrar que uma fatura já foi lançada ou aprovada, mas o sistema-alvo não possuir esse registro (por exemplo, porque o servidor passou por `--reset` ou houve *rollback* no banco de dados), o robô confiará no histórico local, marcará o item como `JA_LANCADO` (ou reaproveitará o protocolo antigo) e **não enviará** a requisição ao servidor — deixando o ERP ou o portal desatualizado.
* **Como o operador descobre:** Ao conferir `lancamentos_erp.csv` ou `robo.log`, o operador verá status `JA_LANCADO` com `tentativas = 0` logo após um *reset* do ambiente, enquanto `sistema/registros/` permanecerá vazio ou com menos lançamentos que o relatório de faturas.
* **Como resolver:** Sempre que o ambiente de destino for reiniciado ou restaurado, o operador deve limpar o estado local antes da execução usando a flag dedicada:
  `python main.py tudo --limpar-estado`