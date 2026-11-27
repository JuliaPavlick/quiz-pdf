"""Rotas do servidor Flask (com a geração trocada por questões prontas)."""

import io
import json

import pytest

import app as servidor


@pytest.fixture
def cliente():
    servidor.app.config["TESTING"] = True
    return servidor.app.test_client()


BASE = "http://127.0.0.1:5050"


def linhas(resp):
    return [json.loads(l) for l in resp.get_data(as_text=True).splitlines() if l.strip()]


def test_pagina_abre(cliente):
    assert cliente.get("/", base_url=BASE).status_code == 200


def test_bloqueia_outro_host_e_outra_origem(cliente):
    assert cliente.get("/", base_url="http://site-malicioso.com:5050").status_code == 403
    resp = cliente.post("/api/executar", base_url=BASE, json={}, headers={"Origin": "https://site-malicioso.com"})
    assert resp.status_code == 403
    resp = cliente.post("/api/executar", base_url=BASE, json={"linguagem": "python", "codigo": "def f(x): return x",
                        "funcao": "f", "testes": []}, headers={"Origin": BASE})
    assert resp.status_code == 200


def test_executar_python_e_sql(cliente):
    r = cliente.post("/api/executar", base_url=BASE, json={
        "linguagem": "python", "codigo": "def f(x): return x * 2", "funcao": "f",
        "testes": [{"entrada": 2, "saida": 4}]}).get_json()
    assert r["resultados"][0]["passou"]
    r = cliente.post("/api/executar", base_url=BASE, json={
        "linguagem": "sql", "codigo": "SELECT n FROM t", "esquema": "CREATE TABLE t (n INTEGER);",
        "testes": [{"dados": "INSERT INTO t VALUES (1);", "esperado": {"colunas": ["n"], "linhas": [[1]]}}]}).get_json()
    assert r["resultados"][0]["passou"]


@pytest.mark.parametrize("corpo", [None, [], {"linguagem": "sql"}, {"funcao": "f", "testes": "x"}])
def test_executar_pedido_invalido(cliente, corpo):
    assert cliente.post("/api/executar", base_url=BASE, json=corpo).status_code == 400


def test_gerar_sem_arquivo_ou_com_pdf_invalido(cliente):
    assert cliente.post("/api/gerar", base_url=BASE, data={}).status_code == 400
    resp = cliente.post("/api/gerar", base_url=BASE, data={"pdf": (io.BytesIO(b"lixo"), "a.pdf")})
    assert resp.status_code == 422 and "a.pdf" in resp.get_json()["erro"]


def test_gerar_pula_arquivo_ruim_e_manda_questoes(cliente, monkeypatch, pdf_estudo):
    pedidos = {}

    def gerar_falso(textos, total, qtd_codigo, linguagem, existentes):
        pedidos.update(arquivos=len(textos), total=total, qtd_codigo=qtd_codigo, linguagem=linguagem, existentes=existentes)
        yield {"tipo": "questao", "prontas": 1, "questao": {"tipo": "assinalar", "enunciado": "Q1"}}

    monkeypatch.setattr(servidor, "gerar_questoes", gerar_falso)
    resp = cliente.post("/api/gerar", base_url=BASE, data={
        "pdf": [(io.BytesIO(pdf_estudo), "bom.pdf"), (io.BytesIO(b"lixo"), "ruim.pdf")],
        "total": "50", "pct_codigo": "50", "linguagem": "sql", "existentes": json.dumps(["Já tenho"])})
    eventos = linhas(resp)
    assert eventos[0]["tipo"] == "lido" and eventos[0]["arquivos"] == 1
    assert "ruim.pdf" in eventos[0]["avisos"][0]
    assert eventos[1]["questao"]["enunciado"] == "Q1"
    assert eventos[-1]["tipo"] == "fim"
    assert pedidos == {"arquivos": 1, "total": 20, "qtd_codigo": 10, "linguagem": "sql", "existentes": ["Já tenho"]}


def test_gerar_avisa_erro_inesperado_em_vez_de_cair(cliente, monkeypatch, pdf_estudo):
    def quebra(*a):
        raise RuntimeError("bug")
        yield

    monkeypatch.setattr(servidor, "gerar_questoes", quebra)
    eventos = linhas(cliente.post("/api/gerar", base_url=BASE, data={"pdf": (io.BytesIO(pdf_estudo), "a.pdf")}))
    assert eventos[-1]["tipo"] == "erro" and "RuntimeError" in eventos[-1]["erro"]


def test_gerar_avisa_ollama_fechado(cliente, monkeypatch, pdf_estudo):
    def fechado(*a):
        raise servidor.ErroModelo("Não consegui falar com o Ollama.")
        yield

    monkeypatch.setattr(servidor, "gerar_questoes", fechado)
    eventos = linhas(cliente.post("/api/gerar", base_url=BASE, data={"pdf": (io.BytesIO(pdf_estudo), "a.pdf")}))
    assert eventos[-1] == {"tipo": "erro", "erro": "Não consegui falar com o Ollama."}
