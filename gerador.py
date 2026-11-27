"""Lê o PDF e pede ao modelo local (Ollama) as questões, uma de cada vez."""

import difflib
import http.client
import io
import json
import os
import random
import re
import urllib.error
import urllib.request

from pypdf import PdfReader

from executor import executar, executar_sql

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
MODELO = os.environ.get("MODELO", "qwen3.5:4b")
TAMANHO_TRECHO = 3500  # caracteres de texto enviados ao modelo por questão
TENTATIVAS = 2  # tentativas no mesmo trecho antes de passar para outro


class ErroPDF(Exception):
    pass


class ErroModelo(Exception):
    pass


# ---------- PDF ----------

def extrair_texto(dados: bytes) -> str:
    try:
        leitor = PdfReader(io.BytesIO(dados))
        if leitor.is_encrypted:
            try:
                leitor.decrypt("")
            except Exception:
                raise ErroPDF("O PDF está protegido por senha.")
        paginas = [p.extract_text() or "" for p in leitor.pages]
    except ErroPDF:
        raise
    except Exception:
        raise ErroPDF("Não foi possível ler o arquivo. Confira se é um PDF válido.")

    texto = "\n".join(paginas)
    texto = "\n".join(linha.strip() for linha in texto.splitlines() if linha.strip())
    if len(texto) < 200:
        raise ErroPDF(
            "Não encontrei texto suficiente no PDF. Se ele for escaneado (só imagens), "
            "o texto não pode ser extraído."
        )
    return texto


def _trechos(texto: str) -> list[str]:
    trechos = [texto[i:i + TAMANHO_TRECHO] for i in range(0, len(texto), TAMANHO_TRECHO)]
    if len(trechos) > 1 and len(trechos[-1]) < 500:  # junta um final muito curto ao anterior
        ultimo = trechos.pop()
        trechos[-1] += ultimo
    return trechos


def dividir_em_trechos(textos: list[str], quantidade: int) -> list[str]:
    """Escolhe `quantidade` trechos espalhados pelos documentos, para as questões cobrirem todos.
    Os trechos dos arquivos são intercalados (1º do A, 1º do B, 2º do A...), então cada arquivo
    recebe questões mesmo que um deles seja bem maior que os outros."""
    por_arquivo = [_trechos(t) for t in textos]
    trechos = []
    for i in range(max(len(p) for p in por_arquivo)):
        trechos += [p[i] for p in por_arquivo if i < len(p)]
    passo = len(trechos) / quantidade
    return [trechos[int(i * passo) % len(trechos)] for i in range(quantidade)]


# ---------- Modelo ----------

def _chamar_modelo(prompt: str, esquema: dict) -> dict:
    corpo = json.dumps({
        "model": MODELO,
        "messages": [{"role": "user", "content": prompt}],
        "format": esquema,
        "stream": False,
        "think": False,
        "options": {"temperature": 0.7, "num_ctx": 8192},
    }).encode()
    req = urllib.request.Request(f"{OLLAMA_URL}/api/chat", corpo, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            resposta = json.load(resp)
    except urllib.error.HTTPError as e:  # o Ollama respondeu, mas com erro (modelo não baixado, sem memória...)
        try:
            detalhe = json.load(e).get("error", "")
        except Exception:
            detalhe = ""
        if "not found" in detalhe:
            raise ErroModelo(f"O modelo {MODELO} não está baixado. Rode no terminal: ollama pull {MODELO}")
        raise ErroModelo(f"O Ollama recusou o pedido ({e.code}): {detalhe or e.reason}")
    except TimeoutError:
        raise ErroModelo("O Ollama demorou demais para responder (mais de 5 minutos).")
    except (urllib.error.URLError, http.client.HTTPException, OSError):
        raise ErroModelo("Não consegui falar com o Ollama. Confira se ele está aberto.")
    except json.JSONDecodeError:
        raise ErroModelo("O Ollama devolveu uma resposta que não consegui ler.")
    # O modelo às vezes devolve JSON quebrado ou que não é um objeto: vira uma tentativa perdida, não um erro
    conteudo = json.loads(resposta.get("message", {}).get("content", ""))
    if not isinstance(conteudo, dict):
        raise ValueError("resposta do modelo não é um objeto")
    return conteudo


ESQUEMA_ASSINALAR = {
    "type": "object",
    "properties": {
        "enunciado": {"type": "string"},
        "resposta_correta": {"type": "string"},
        "explicacao": {"type": "string"},
        "alternativas_erradas": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 3},
    },
    "required": ["enunciado", "resposta_correta", "explicacao", "alternativas_erradas"],
}

ESQUEMA_CODIGO = {
    "type": "object",
    "properties": {
        "enunciado": {"type": "string"},
        "funcao": {"type": "string"},
        "parametro": {"type": "string"},
        "solucao": {"type": "string"},
        "testes": {
            "type": "array",
            "minItems": 3,
            "maxItems": 6,
            "items": {
                "type": "object",
                "properties": {
                    "entrada": {},
                    "saida": {},
                },
                "required": ["entrada", "saida"],
            },
        },
    },
    "required": ["enunciado", "funcao", "parametro", "solucao", "testes"],
}


def _prompt_assinalar(trecho: str, evitar: list[str]) -> str:
    return f"""Você é um professor criando uma prova. Leia o trecho de material de estudo abaixo e crie
UMA questão de múltipla escolha, em português, sobre um conceito importante do trecho.

Regras:
- "resposta_correta": a resposta certa, de acordo com o trecho.
- "explicacao": 1 ou 2 frases, baseadas no trecho, dizendo por que essa resposta está certa.
- "alternativas_erradas": 3 respostas plausíveis, mas que o trecho mostra estarem ERRADAS.
- Não escreva letras (A, B...) no começo das alternativas.
- A questão deve poder ser respondida só com o trecho.
{_evitar(evitar)}
TRECHO:
\"\"\"
{trecho}
\"\"\""""


def _prompt_codigo(trecho: str, evitar: list[str]) -> str:
    return f"""Você é um professor de programação. Leia o trecho de material de estudo abaixo e crie
UM exercício curto de programação em Python, em português, relacionado ao conteúdo do trecho.
Se o trecho não for sobre programação, invente um problema simples que use dados ou ideias do trecho
(por exemplo: calcular, filtrar, contar ou formatar algo citado nele).

Regras:
- O aluno deve escrever UMA função Python que recebe UM único parâmetro.
  "funcao" é o nome da função (snake_case) e "parametro" o nome do parâmetro.
  Se precisar de vários valores, o parâmetro pode ser uma lista ou um dicionário.
- "enunciado": explique o que a função recebe e o que deve devolver, de forma clara.
- "solucao": o código completo de uma solução correta (def ...), só com a biblioteca padrão.
- "testes": de 3 a 6 casos. "entrada" é o valor passado no parâmetro; "saida" é o valor que a função devolve.
  Use apenas números, textos, booleanos, listas e dicionários.
{_evitar(evitar)}
TRECHO:
\"\"\"
{trecho}
\"\"\""""


def _livre(livre: bool) -> str:
    if not livre:
        return ""
    return ("\n\nObservação: o material é curto e já rendeu as questões mais óbvias. Você pode criar a questão "
            "sobre o ASSUNTO GERAL do trecho, usando conhecimento comum desse assunto, mesmo que o detalhe "
            "não esteja escrito nele. Continue no mesmo tema e nível do material.")


def _evitar(enunciados: list[str]) -> str:
    if not enunciados:
        return ""
    lista = "\n".join(f"  * {e[:150]}" for e in enunciados[-8:])
    return f"- Não repita estas questões já feitas:\n{lista}\n"


# ---------- Validação ----------

def _questao_assinalar(trecho: str, evitar: list[str], usadas: set[str], livre: bool = False) -> dict | None:
    q = _chamar_modelo(_prompt_assinalar(trecho, evitar) + _livre(livre), ESQUEMA_ASSINALAR)
    certa = str(q.get("resposta_correta", "")).strip()
    alternativas = [certa] + [str(a).strip() for a in q.get("alternativas_erradas", [])]
    # Descarta alternativas vazias, repetidas ou de uma letra só ("A", "b"), que o modelo às vezes inventa
    if len(alternativas) != 4 or len({a.lower() for a in alternativas}) != 4             or any(len(a) < 2 for a in alternativas) or not str(q.get("enunciado", "")).strip():
        return None

    # Embaralha para a resposta certa não cair sempre na mesma posição
    random.shuffle(alternativas)
    return {
        "tipo": "assinalar",
        "enunciado": q["enunciado"].strip(),
        "alternativas": alternativas,
        "correta": alternativas.index(certa),
        "explicacao": str(q.get("explicacao", "")).strip(),
    }


def _questao_codigo(trecho: str, evitar: list[str], usadas: set[str], livre: bool = False) -> dict | None:
    q = _chamar_modelo(_prompt_codigo(trecho, evitar) + _livre(livre), ESQUEMA_CODIGO)
    funcao = str(q.get("funcao", "")).strip()
    parametro = str(q.get("parametro", "")).strip()
    if not funcao.isidentifier() or not parametro.isidentifier() or funcao in usadas:
        return None
    testes = [{"entrada": t["entrada"], "saida": t["saida"]} for t in q.get("testes", [])
              if isinstance(t, dict) and "entrada" in t and "saida" in t]

    # O modelo pequeno às vezes erra a saída esperada. Roda a solução dele contra os testes
    # e só fica com os que ela passa: assim nenhum teste exige uma resposta errada.
    resultado = executar(q.get("solucao", ""), funcao, testes)
    validos = [t for t, r in zip(testes, resultado["resultados"]) if r["passou"]]
    if len(validos) < 2:
        return None

    return {
        "tipo": "codigo",
        "linguagem": "python",
        "enunciado": q["enunciado"].strip(),
        "funcao": funcao,
        "modelo_codigo": f"def {funcao}({parametro}):\n    # escreva sua solução aqui\n    pass\n",
        "testes": validos,
    }


ESQUEMA_SQL = {
    "type": "object",
    "properties": {
        "enunciado": {"type": "string"},
        "tabelas": {"type": "string"},
        "dados": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 3},
        "solucao": {"type": "string"},
    },
    "required": ["enunciado", "tabelas", "dados", "solucao"],
}


def _prompt_sql(trecho: str, evitar: list[str]) -> str:
    return f"""Você é um professor de banco de dados. Leia o trecho de material de estudo abaixo e crie
UM exercício de SQL, em português, em que o aluno escreve UMA consulta SELECT.
O exercício deve praticar um assunto do trecho (por exemplo: filtros, JOIN, GROUP BY, funções de agregação,
subconsultas, ORDER BY). Se o trecho não for sobre SQL, crie tabelas com dados relacionados ao assunto dele.

Regras (o banco é SQLite):
- "tabelas": os comandos CREATE TABLE (1 a 3 tabelas pequenas, nomes em português, sem acentos).
- "dados": 3 roteiros DIFERENTES de INSERT INTO para essas tabelas, cada um com 3 a 8 linhas por tabela.
  Cada roteiro é um caso de teste separado; varie os valores para a consulta dar resultados diferentes.
- "solucao": a consulta SELECT correta, compatível com SQLite (sem TOP, sem ILIKE).
- "enunciado": uma frase curta com a ideia do exercício (ele será reescrito depois).
{_evitar(evitar)}
TRECHO:
\"\"\"
{trecho}
\"\"\""""


ESQUEMA_ENUNCIADO = {
    "type": "object",
    "properties": {"enunciado": {"type": "string"}},
    "required": ["enunciado"],
}

ESQUEMA_RESPOSTA = {
    "type": "object",
    "properties": {"consulta": {"type": "string"}},
    "required": ["consulta"],
}

TENTATIVAS_ENUNCIADO = 2


def _redigir_enunciado_sql(tabelas: str, solucao: str, esperado: dict, ordenado: bool, ideia: str) -> str:
    """Escreve o enunciado olhando a consulta-gabarito, para o texto descrever exatamente o que ela faz."""
    colunas = ", ".join(esperado["colunas"])
    exemplo = "\n".join(str(tuple(l)) for l in esperado["linhas"][:5])
    ordem = ("O resultado TEM ORDENAÇÃO: diga por qual coluna e se é crescente ou decrescente."
             if ordenado else "A consulta não ordena: não peça nenhuma ordenação.")
    prompt = f"""Escreva o enunciado de um exercício de SQL, em português, para o aluno chegar exatamente
ao mesmo resultado desta consulta-gabarito (que o aluno NÃO verá).

TABELAS:
{tabelas}

CONSULTA-GABARITO:
{solucao}

COLUNAS DO RESULTADO, NESTA ORDEM: {colunas}
EXEMPLO DE LINHAS DO RESULTADO:
{exemplo}

IDEIA ORIGINAL: {ideia}

Regras do enunciado:
- 2 a 4 frases, em texto corrido, sem títulos nem listas numeradas e sem markdown.
- Descreva O QUE o resultado deve conter: cada condição de filtro com os valores exatos, agrupamentos e cálculos.
- Diga as colunas do resultado na ordem, explicando o que cada uma contém.
- {ordem}
- Se a consulta usa DISTINCT ou agrupa, deixe claro que não pode haver repetição.
- NÃO diga como escrever a consulta (não exija nem proíba JOIN, subconsulta etc.) e NÃO mostre SQL."""
    q = _chamar_modelo(prompt, ESQUEMA_ENUNCIADO)
    return str(q.get("enunciado", "")).strip()


def _enunciado_resolvivel(enunciado: str, tabelas: str, testes: list[dict]) -> bool:
    """Prova real: o modelo resolve o enunciado sem ver o gabarito. Se a consulta dele não chegar ao
    resultado esperado em todos os testes, o enunciado está ambíguo ou errado."""
    prompt = f"""Resolva este exercício de SQL (banco SQLite). Responda só com a consulta SELECT.

TABELAS:
{tabelas}

EXERCÍCIO:
{enunciado}"""
    consulta = str(_chamar_modelo(prompt, ESQUEMA_RESPOSTA).get("consulta", ""))
    resultado = executar_sql(consulta, tabelas, testes)
    return all(r["passou"] for r in resultado["resultados"])


def _ordena_no_fim(consulta: str) -> bool:
    """True se a consulta principal tem ORDER BY (ignora os que estão dentro de parênteses e textos)."""
    sem_textos = re.sub(r"'(?:[^']|'')*'", "''", consulta)
    nivel, fora = 0, []
    for c in sem_textos:
        nivel += c == "("
        fora.append(c if nivel == 0 else " ")
        nivel -= c == ")" and nivel > 0
    return bool(re.search(r"\border\s+by\b", "".join(fora), re.IGNORECASE))


def _questao_sql(trecho: str, evitar: list[str], usadas: set[str], livre: bool = False) -> dict | None:
    q = _chamar_modelo(_prompt_sql(trecho, evitar) + _livre(livre), ESQUEMA_SQL)
    tabelas, solucao = str(q.get("tabelas", "")).strip(), str(q.get("solucao", "")).strip()
    dados = [str(d).strip() for d in q.get("dados", []) if str(d).strip()]
    if not tabelas or not solucao or not str(q.get("enunciado", "")).strip() or solucao.lower() in usadas:
        return None

    # Roda a solução do modelo em cada conjunto de dados: o resultado dela vira o esperado.
    # Conjuntos que dão erro ou cujo resultado depende de empates na ordenação são descartados.
    ordenado = _ordena_no_fim(solucao)
    calculo = executar_sql(solucao, tabelas, [{"dados": d, "esperado": None, "ordenado": ordenado} for d in dados],
                           gerando=True)
    validos = [(d, r) for d, r in zip(dados, calculo["resultados"])
               if not r["erro"] and r["obtido"] and not r.get("instavel")]
    if len(validos) < 2 or not any(r["obtido"]["linhas"] for _, r in validos):
        return None
    if len({str(r["obtido"]["linhas"]) for _, r in validos}) < 2 and len(validos) < 3:
        return None  # todos os casos com a mesma resposta não testam nada

    # O primeiro conjunto vira o exemplo mostrado na tela: prefere um com resultado não vazio
    validos.sort(key=lambda par: not par[1]["obtido"]["linhas"])
    testes = [{"dados": d, "esperado": r["obtido"], "ordenado": ordenado} for d, r in validos]
    enunciado = None
    for _ in range(TENTATIVAS_ENUNCIADO):
        texto = _redigir_enunciado_sql(tabelas, solucao, testes[0]["esperado"], ordenado, q["enunciado"])
        if texto and "select" not in texto.lower() and _enunciado_resolvivel(texto, tabelas, testes):
            enunciado = texto
            break
    if not enunciado:
        return None

    return {
        "tipo": "codigo",
        "linguagem": "sql",
        "enunciado": enunciado,
        "esquema": tabelas,
        "exemplo_tabelas": validos[0][1]["tabelas"],
        "modelo_codigo": "-- escreva sua consulta aqui\nSELECT ",
        "chave": solucao.lower(),
        "testes": testes,
    }


def _repetida(enunciado: str, feitas: list[str]) -> bool:
    """Evita duas questões quase iguais (acontece quando o PDF é curto)."""
    return any(difflib.SequenceMatcher(None, enunciado.lower(), f.lower()).ratio() > 0.7 for f in feitas)


def gerar_questoes(textos: list[str], total: int, qtd_codigo: int, linguagem: str = "sql",
                   ja_existentes: list[str] | None = None):
    """Gera as questões uma a uma, devolvendo eventos para a tela mostrar o progresso:
    {"tipo": "questao", "prontas": n, "questao": dict ou None} e {"tipo": "aviso", "mensagem": ...}.

    Questões que não passam na verificação são repostas com outro trecho do material. Se mesmo assim
    faltar, avisa e entra no modo ampliado: trechos maiores e questões sobre o assunto geral do material.
    `ja_existentes` são enunciados que o aluno já tem (pedido de "gerar mais"), para não repetir."""
    fila = ["codigo"] * qtd_codigo + ["assinalar"] * (total - qtd_codigo)
    random.shuffle(fila)
    trechos = dividir_em_trechos(textos, total * 2)
    pedaco = iter(trechos[0::2] + trechos[1::2])  # primeiro um trecho de cada região; os outros ficam para reposições
    reposicoes = total
    ampliado = False
    feitas: list[str] = list(ja_existentes or [])
    prontas = 0
    funcoes: set[str] = set()  # funções/consultas já usadas, para não repetir o mesmo exercício

    while fila:
        tipo = fila.pop(0)
        if ampliado:  # dois trechos seguidos do material, para dar mais contexto ao modelo
            i = random.randrange(len(trechos))
            trecho = trechos[i] + "\n" + trechos[(i + 1) % len(trechos)] if len(trechos) > 1 else trechos[0]
        else:
            trecho = next(pedaco, None) or random.choice(trechos)
        if tipo == "assinalar":
            criar = _questao_assinalar
        else:
            criar = _questao_sql if linguagem == "sql" else _questao_codigo
        questao = None
        for _ in range(TENTATIVAS):
            try:
                questao = criar(trecho, feitas, funcoes, ampliado)
            except ErroModelo:
                raise
            except Exception:  # JSON quebrado, campo com tipo inesperado etc.: tentativa perdida
                questao = None
            if questao and _repetida(questao["enunciado"], feitas):
                questao = None
            if questao:
                break
        if questao:
            prontas += 1
            feitas.append(questao["enunciado"])
            if questao["tipo"] == "codigo":
                funcoes.add(questao.pop("chave", None) or questao["funcao"])
        elif reposicoes:
            reposicoes -= 1
            fila.append(tipo)
        elif not ampliado:
            ampliado = True
            reposicoes = total
            fila.append(tipo)
            yield {"tipo": "aviso", "mensagem":
                   f"O material rendeu só {prontas} de {total} questões boas. Buscando mais com trechos maiores e "
                   "sobre o assunto geral do material (essas podem ir um pouco além do que está escrito nele)."}
        yield {"tipo": "questao", "prontas": prontas, "questao": questao}
