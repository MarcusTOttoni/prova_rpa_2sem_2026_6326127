# ContaFacil RPA — Automação de Contas a Pagar

Solução de automação robótica de processos (RPA) desenvolvida em Python 3.10+ para o setor de **Contas a Pagar** da **ContaFacil BPO**, integrando triagem de lotes, lançamento em ERP legado desktop, raspagem de catálogo, leitura de faturas em PDF com câmbio paralelo, envio resiliente para API REST, aprovação web via Selenium e notificação gerencial por e-mail.

---

## 1. Arquitetura da Solução

### 1.1 Estrutura de Diretórios e Módulos

```text
robo/
├── main.py                  # Orquestrador CLI (dicionário de despacho e menu interativo)
├── config/
│   └── settings.py          # Carregamento, tipagem estrita e mascaramento de variáveis (.env)
├── modules/
│   ├── logger.py            # RotatingFileHandler (1 MB, 3 backups) + Filtro LGPD para e-mails
│   ├── estado.py            # Persistência atômica thread-safe em estado/estado.json
│   ├── lotes.py             # Higienização CSV, validação de DV de CNPJ e regras de alçada
│   ├── desktop.py           # Automação UI no ERP Legado via PyAutoGUI com evidências PNG
│   ├── catalogo.py          # Raspagem HTML respeitando /robots.txt e Crawl-delay
│   ├── faturas.py           # Extração PDF (Regex), câmbio assíncrono (asyncio) e Excel (4 abas)
│   ├── erp.py               # Fila produtor-consumidor (Queue + 3 workers) com retry tenacity
│   ├── portal.py            # Automação Selenium (WebDriverWait, Select, iframe, confirm, abas)
│   └── notificacao.py       # Consolidação de indicadores e envio SMTP com anexo Excel
├── docs/
│   ├── PDD.md               # Process Definition Document (Matriz, AS-IS/TO-BE, SoD, Idempotência)
│   └── USO_DE_IA.md         # Registro transparente do uso de IA no desenvolvimento
├── tests/
│   └── test_lotes.py        # Testes unitários isolados das regras de negócio puras (pytest)
├── saida/                   # Arquivos CSV, XLSX, logs e evidências gerados pelo robô
├── estado/                  # Controle local de idempotência (ignorado pelo Git)
├── .env.example             # Modelo de variáveis de ambiente sem credenciais reais
└── requirements.txt         # Dependências com versões fixadas
```

### 1.2 Diagrama de Fluxo (`python main.py tudo`)

```text
  [dados/lotes/*.csv] ──► (1. lotes) ──► [saida/lote_resultado.csv] ──► (desktop*) ──► [ERP Tkinter + PNGs]
                                │
  [Portal /catalogo/] ──► (2. catalogo) ─► [saida/catalogo.csv]
                                │
  [dados/faturas/*.pdf] ─► (3. faturas) ──► [saida/relatorio_faturas.xlsx (4 abas)]
        ▲                       │
  [API Cotação]                 ▼
  (USD/EUR async)         (4. erp) ──► [Queue + 3 Workers + Retry 503] ──► [saida/lancamentos_erp.csv]
                                │                                                  │
  [Portal Web] ─────────► (5. portal) ─► [saida/portal_pendencias.csv & aprovacoes.csv] ◄── [estado.json]
                                │
                                ▼
                          (6. email) ──► [SMTP com relatorio_faturas.xlsx anexado]
```
*\*Nota: O comando `desktop` é executado separadamente enquanto a janela gráfica do ERP Legado estiver ativa na tela.*

---

## 2. Instalação e Configuração

### 2.1 Instalação de Dependências
Entre na pasta `robo/`, crie e ative um ambiente virtual e instale as bibliotecas fixadas:

```bash
cd robo
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

pip install -r requirements.txt
```

### 2.2 Configuração do Ambiente (`.env`)
Copie o arquivo modelo `.env.example` para `.env` dentro da pasta `robo/` e preencha os valores do ambiente:

```bash
cp robo/.env.example robo/.env
```

Verifique se as variáveis foram carregadas e tipadas corretamente (senhas e tokens são exibidos mascarados como `****`):

```bash
cd robo
python main.py config
```

---

## 3. Como Executar

Certifique-se de que o servidor de testes esteja rodando em outro terminal (`python sistema/servidor.py --reset`). Dentro da pasta `robo/`:

| Comando | Descrição |
| :--- | :--- |
| `python main.py` | Abre o menu interativo em laço (`while True`) com opções de `1` a `9` e `0 - Sair`. |
| `python main.py config` | Exibe todas as variáveis de configuração com seus tipos Python e segredos mascarados. |
| `python main.py lote` | Processa `lote_01.csv` a `lote_03.csv` e gera `saida/lote_resultado.csv`. |
| `python main.py desktop` | Digita os pagamentos `APROVADO` na janela aberta do `erp_desktop.py` e salva evidências. |
| `python main.py catalogo` | Lê `/robots.txt`, respeita o `Crawl-delay` e gera `saida/catalogo.csv`. |
| `python main.py faturas` | Extrai os PDFs, consulta cotações USD/EUR em paralelo e gera `saida/relatorio_faturas.xlsx`. |
| `python main.py erp` | Envia as faturas válidas para a API do ERP usando fila e *workers* com *retry* exponencial. |
| `python main.py portal` | Extrai pendências e aprova faturas dentro da alçada no Portal via Selenium. |
| `python main.py email` | Envia o resumo consolidado por e-mail com `relatorio_faturas.xlsx` em anexo. |
| `python main.py tudo` | Executa `lote`, `catalogo`, `faturas`, `erp`, `portal` e `email` em sequência. |
| `python main.py tudo --limpar-estado` | Apaga `estado/estado.json` antes de executar o fluxo completo do zero. |

Para rodar os testes unitários automatizados:
```bash
pytest
```

---

## 4. Decisões Técnicas e Limitações

4. **Nomeação do módulo de e-mail como `notificacao.py` e sanitização LGPD centralizada (`logger.py`)**
   * **Decisão:** Nomear o módulo de disparo SMTP como `modules/notificacao.py` e centralizar no `logger.py` a função reutilizável `mascarar_email(...)` com `logger.propagate = False`.
   * **Alternativa descartada:** Criar um arquivo `modules/email.py` e registrar e-mails completos dos fornecedores ou destinatários diretamente nas mensagens de log.
   * **Motivo:** Um arquivo chamado `email.py` dentro do pacote sobrescreve o módulo nativo `email` da biblioteca padrão do Python (`email.message`), enquanto `mascarar_email(...)` garante conformidade com a LGPD nos logs de execução (`robo.log`) e `propagate = False` evita duplicação de linhas no console durante os testes.

2. **Exceção dedicada (`ErroTransitorioErp`) para *retry* seletivo com `tenacity` (`erp.py`)**
   * **Decisão:** Encapsular apenas falhas de rede/timeout e respostas `HTTP 503` em uma exceção interna customizada, configurando o `tenacity` para repetir exclusivamente esse tipo de erro.
   * **Alternativa descartada:** Aplicar `@retry` genérico sobre qualquer `requests.HTTPError` ou `Exception`.
   * **Motivo:** Erros definitivos como `HTTP 400` (payload inválido) ou `HTTP 401` (token incorreto) não se resolvem com novas tentativas; repeti-los desperdiçaria tempo e sobrecarregaria a API desnecessariamente.

3. **Leitura tipada (`dtype=str`) no cruzamento de fornecedores (`faturas.py` e `erp.py`)**
   * **Decisão:** Forçar `dtype=str` ao ler documentos/NIFs do Excel com `pandas`.
   * **Alternativa descartada:** Usar `pd.read_excel()` com inferência automática de tipos.
   * **Motivo:** NIFs estrangeiros de 9 dígitos puramente numéricos seriam inferidos como `float64` (ex.: `123456789.0`), corrompendo a chave de busca e classificando indevidamente fornecedores válidos como `FORNECEDOR_NAO_CADASTRADO`.

4. **Nomeação do módulo de e-mail como `notificacao.py` e filtragem LGPD no `logger.py`**
   * **Decisão:** Nomear o arquivo como `modules/notificacao.py` e acoplar um `logging.Filter` (`FiltroLgpd`) diretamente ao logger raiz da aplicação.
   * **Alternativa descartada:** Criar um arquivo `modules/email.py` e depender de chamadas manuais de mascaramento antes de cada `logger.info()`.
   * **Motivo:** Um arquivo chamado `email.py` no `sys.path` sombreia o pacote nativo `email` do Python (`email.message`), enquanto o `logging.Filter` garante que nenhum e-mail vaze nos logs mesmo se um desenvolvedor esquecer de mascarar a string.

### 4.2 Limitações Conhecidas e Melhorias Futuras

1. **Fragilidade de coordenadas fixas e foco de janela no `desktop.py`**
   * **Limitação:** A automação via PyAutoGUI depende de a janela `"ERP Legado - Contas a Pagar"` permanecer visível, sem bloqueio de tela e sem que o usuário mova o mouse ou clique em outra janela durante a digitação. Além disso, o clique inicial no primeiro campo assume a geometria padrão `480x300` do Tkinter.
   * **Como corrigir:** Substituir coordenadas relativas por localização visual via `pyautogui.locateCenterOnScreen()` usando recortes dos rótulos dos campos ou migrar a interação desktop para automação baseada em árvore de acessibilidade (`pywinauto` / UI Automation), que identifica controles nativos independentemente da posição ou resolução da tela.

2. **Execução síncrona sequencial das aprovações no `portal.py` e dependência de layout PDF rígido no `faturas.py`**
   * **Limitação:** O Selenium processa as faturas aprovadas no portal uma a uma (abrindo `aprovar.html`, `iframe`, `confirm` e aba de comprovante sequencialmente), o que torna a etapa lenta se houver centenas de pendências. Paralelamente, as expressões regulares de `faturas.py` cobrem apenas os 3 leiautes mapeados da ContaFacil BPO.
   * **Como corrigir:** Para o portal, utilizar chamadas HTTP autenticadas diretamente ao endpoint interno (`/api/portal/aprovar`) após obter o cookie de sessão, reservando o navegador apenas quando necessário. Para PDFs de novos fornecedores, implementar templates configuráveis por CNPJ ou extração assistida por OCR/LayoutLM com validação de esquema antes da gravação.
