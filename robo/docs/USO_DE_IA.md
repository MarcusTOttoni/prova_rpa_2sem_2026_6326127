# USO DE IA no projeto

# Ferramenta: Google Antigravity (assistente de IA em modo tutor).
Neste projeto, eu ultilizei o Google Antigravity como tutor do projeto, como pedido nos avisos, o sistema ultilizado no Antigravity foi o gemini 4 hydrogen

# Principais tópicos de como eu ultilizei a ferramenta (quais perguntas foram feitas)
### 1 Ambiente e Git: 
dúvidas sobre criação/ativação da .venv, local correto da pasta robo/ na raiz do fork e uso do requirements.txt. Realizei várias perguntas para a assistente de IA, para que eu pudesse ultilizar e criar as pastas e arquivos da melhor maneira

### 2 Estrutura e Object Calisthenics
Como nesse projeto eu optei por seguir as regras e estrutura do Object Calisthenics, tive muitas dúvidas sobre como organizar os códigos para seguir essas boas práticas
settings.py, logger.py, main.py, estes foram os arquivos principais a serem revisados pelo assistente para que eu conseguisse aplicar early return, dicionário de despacho e remoção de credenciais padrão do código, entre outras regras.

### 3 Concorrência e idempotência
(estado.py) revisão que levou à escrita atômica (estado.tmp + .replace()) e unificação do threading.Lock nas gravações. Eu sempre pedia para o assistente revisar as minhas decisões técnicas, para que eu pudesse ter mais aproveitamento na escrita do código.

### 4 Revisão dos módulos e depuração de erros
(lotes.py, desktop.py, catalogo.py, faturas.py, erp.py, portal.py, notificacao.py). Eu pedia ela revisar os códigos feitos, e desse dicas de como melhorar, principais pontos e etc, assim como dicas para extração de informações de dentro dos links de html e dos PDFs como:(Ctrl + U), uso de dtype=str ao ler documentos no Excel, diagnóstico de HTTP 401 por .env vazio, ajuste de --headless no Chrome no Windows e proteção de test_lotes.py contra leitura do .env

### 5 Aproveitamento
Como a IA foi ultilizada como tutora nesse projeto, toda vez que eu fazia algum tipo de alteração, ou criação de código eu enviava pra ela e perguntava como podia melhorar/aprimorar os códigos, assim eu conseguia aperfeiçoar e refinar cada arquivo feito por mim. Além de mandar os erros causados para ela me explicar o que aconteceu e como resolver, facilitando na correção deles