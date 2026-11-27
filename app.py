"""Servidor: recebe o PDF, devolve as questões aos poucos e roda o código das respostas."""

import json

from flask import Flask, Response, jsonify, request, send_from_directory

from executor import executar, executar_sql
from gerador import ErroModelo, ErroPDF, extrair_texto, gerar_questoes

app = Flask(__name__, static_folder="static")
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # até 50 MB somando todos os PDFs

MAX_QUESTOES = 20
MAX_ARQUIVOS = 10
PORTA = 5050
ENDERECOS = {f"127.0.0.1:{PORTA}", f"localhost:{PORTA}"}


@app.before_request
def so_esta_pagina():
    """O servidor executa código: só atende a própria página. Bloqueia outros sites que tentem mandar
    pedidos para cá pelo navegador (via Origin) e o truque de "DNS rebinding" (via Host)."""
    if request.host not in ENDERECOS:
        return jsonify(erro="Endereço não permitido."), 403
    origem = request.headers.get("Origin")
    if request.method == "POST" and origem and origem.split("//", 1)[-1] not in ENDERECOS:
        return jsonify(erro="Origem não permitida."), 403


@app.get("/")
def inicio():
    return send_from_directory("static", "index.html")


@app.post("/api/gerar")
def gerar():
    arquivos = [a for a in request.files.getlist("pdf") if a.filename]
    if not arquivos:
        return jsonify(erro="Escolha pelo menos um arquivo PDF."), 400
    if len(arquivos) > MAX_ARQUIVOS:
        return jsonify(erro=f"Envie no máximo {MAX_ARQUIVOS} arquivos por vez."), 400
    try:
        total = max(1, min(MAX_QUESTOES, int(request.form.get("total", 10))))
        pct_codigo = max(0, min(100, int(request.form.get("pct_codigo", 30))))
    except ValueError:
        return jsonify(erro="Quantidade ou proporção inválida."), 400

    # Lê cada PDF; os que não puderem ser lidos são pulados, com aviso na tela
    textos, problemas = [], []
    for arquivo in arquivos:
        try:
            textos.append(extrair_texto(arquivo.read()))
        except ErroPDF as e:
            problemas.append(f"{arquivo.filename}: {e}")
    if not textos:
        return jsonify(erro="\n".join(problemas)), 422

    qtd_codigo = round(total * pct_codigo / 100)
    linguagem = "python" if request.form.get("linguagem") == "python" else "sql"
    try:  # enunciados que o aluno já tem, quando ele pede para gerar mais
        ja_existentes = [str(e) for e in json.loads(request.form.get("existentes", "[]"))][:100]
    except (ValueError, TypeError):
        ja_existentes = []

    # Resposta em partes (uma linha JSON por evento), para a tela mostrar o progresso
    def eventos():
        yield linha(tipo="lido", arquivos=len(textos), caracteres=sum(map(len, textos)), total=total,
                    avisos=problemas)
        try:
            for evento in gerar_questoes(textos, total, qtd_codigo, linguagem, ja_existentes):
                yield linha(total=total, **evento)
        except ErroModelo as e:
            yield linha(tipo="erro", erro=str(e))
            return
        except Exception as e:  # nunca deixar a resposta morrer sem explicação
            app.logger.exception("falha inesperada ao gerar questões")
            yield linha(tipo="erro", erro=f"Erro inesperado ao gerar as questões: {type(e).__name__}: {e}")
            return
        yield linha(tipo="fim")

    return Response(eventos(), mimetype="application/x-ndjson")


@app.post("/api/executar")
def rodar():
    dados = request.get_json(silent=True)
    if not isinstance(dados, dict):
        return jsonify(erro="Pedido inválido."), 400
    if dados.get("linguagem") == "sql":
        testes = dados.get("testes", [])
        if not isinstance(testes, list) or not dados.get("esquema"):
            return jsonify(erro="Pedido inválido."), 400
        return jsonify(executar_sql(dados.get("codigo", ""), dados["esquema"], testes))
    codigo, funcao, testes = dados.get("codigo", ""), dados.get("funcao", ""), dados.get("testes", [])
    if not isinstance(testes, list) or not funcao:
        return jsonify(erro="Pedido inválido."), 400
    return jsonify(executar(codigo, funcao, testes))


@app.errorhandler(413)
def grande_demais(_):
    return jsonify(erro="Os arquivos são grandes demais (máximo de 50 MB no total)."), 413


def linha(**dados) -> str:
    return json.dumps(dados, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    # Só aceita conexões deste computador, porque o servidor executa código Python
    app.run(host="127.0.0.1", port=PORTA, threaded=True)
