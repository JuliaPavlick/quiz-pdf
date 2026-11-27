# Questões do PDF

Envie um ou mais PDFs (até 10: apostilas, material de estudo, documentação) e pratique com questões geradas a partir deles:

- **Assinalar**: 4 alternativas. Ao responder, você vê se acertou e uma explicação curta.
- **Código em SQL** (padrão): a questão mostra as tabelas e dados de exemplo; você escreve uma consulta e clica em **Executar testes**.
  Ela roda num banco SQLite em memória com 3 conjuntos de dados diferentes e o resultado é comparado com o esperado.
- **Código em Python** (opcional): você escreve uma função e ela é testada com vários casos.

As questões aparecem conforme ficam prontas. Se o material render menos questões boas do que o pedido,
a tela avisa e o gerador continua buscando com trechos maiores e sobre o assunto geral do material.
O botão **Gerar mais questões** acrescenta outras, sem repetir as que você já tem.

Não tem banco de dados nem login. As questões e respostas ficam só na página e somem ao recarregar.

## Como rodar

O jeito mais fácil: dois cliques em `abrir.bat` (ou no atalho **Questões do PDF** da Área de Trabalho).
Ele prepara o ambiente na primeira vez, abre o Ollama se estiver fechado, liga o servidor e abre o
navegador quando estiver pronto. Para desligar, feche a janela do servidor.

Pelo terminal:

Precisa do [Ollama](https://ollama.com) aberto, com o modelo baixado:

```powershell
ollama pull qwen3.5:4b
```

Na pasta do projeto:

```powershell
uv venv .venv
uv pip install -p .venv\Scripts\python.exe -r requirements.txt
.venv\Scripts\python app.py
```

Depois abra http://127.0.0.1:5050.

Para usar outro modelo do Ollama: `$env:MODELO = "qwen3.5:2b"` antes do último comando. O 2b é mais rápido, mas erra mais.

## Estrutura

| Arquivo | O que faz |
|---|---|
| `app.py` | Servidor Flask. Tem a rota da página, `POST /api/gerar` (recebe o PDF e devolve as questões aos poucos, uma linha JSON por questão) e `POST /api/executar` (roda o código contra os testes). |
| `gerador.py` | Extrai o texto dos PDFs com `pypdf`, divide em trechos (intercalando os arquivos) e pede ao modelo local (Ollama) uma questão por trecho, em JSON. Descarta questões malformadas ou repetidas. Nos exercícios de código, roda a solução do próprio modelo e usa o resultado dela como gabarito; no SQL, descarta dados de teste cujo resultado depende de empate na ordenação. O enunciado de SQL é escrito a partir do gabarito e passa por uma prova real: o modelo tenta resolvê-lo sem ver o gabarito e, se não chegar ao mesmo resultado, a questão é descartada e reposta com outro trecho. |
| `executor.py` | Roda a resposta num processo separado, com limite de 5 segundos: a consulta SQL num SQLite em memória (um banco novo por teste) ou a função Python. Compara com o esperado; no SQL, a ordem das linhas só conta se o gabarito tiver `ORDER BY`. |
| `static/` | A página: `index.html`, `estilo.css` e `app.js` (envio, progresso, navegação, editor CodeMirror e resumo). |

## Segurança

O servidor executa código (a sua resposta e as soluções que o modelo escreve), então:

- só aceita conexões do próprio computador (`127.0.0.1`) e só atende pedidos vindos da própria página
  (outros sites abertos no navegador não conseguem usá-lo);
- o código roda num processo separado, com limite de 5 segundos, que bloqueia rodar programas, acessar a
  rede e gravar ou apagar arquivos; no SQL, `ATTACH` e valores gigantes também são bloqueados.

Não é uma caixa de areia perfeita: use só com material em que você confia.

## Testes

```powershell
uv pip install -p .venv\Scripts\python.exe -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

Os testes cobrem o executor (correção de Python e SQL, bloqueios), o gerador (com o modelo trocado por
respostas prontas, então não precisam do Ollama) e as rotas do servidor.
