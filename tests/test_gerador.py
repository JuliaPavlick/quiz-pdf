"""Geração das questões, com o modelo trocado por respostas prontas (não precisa do Ollama)."""

import pytest

import gerador
from conftest import pdf_com_texto


# ---------- PDF e trechos ----------

def test_extrai_texto_do_pdf(pdf_estudo):
    texto = gerador.extrair_texto(pdf_estudo)
    assert "GROUP BY" in texto


def test_pdf_invalido_ou_sem_texto():
    with pytest.raises(gerador.ErroPDF, match="PDF válido"):
        gerador.extrair_texto(b"isto nao e um pdf")
    with pytest.raises(gerador.ErroPDF, match="escaneado"):
        gerador.extrair_texto(pdf_com_texto(["pouco texto"]))


def test_trechos_cobrem_todos_os_arquivos():
    trechos = gerador.dividir_em_trechos(["A" * 12000, "B" * 3600], 6)
    assert len(trechos) == 6
    assert any(t.startswith("B") for t in trechos)


def test_trechos_de_arquivo_curto_com_final_pequeno():
    # 2 trechos com o último curto: antes isso dava IndexError
    trechos = gerador.dividir_em_trechos(["x" * (gerador.TAMANHO_TRECHO + 100)], 3)
    assert len(trechos) == 3 and len(trechos[0]) == gerador.TAMANHO_TRECHO + 100


# ---------- ORDER BY ----------

@pytest.mark.parametrize("consulta, esperado", [
    ("SELECT a FROM t ORDER BY a", True),
    ("select a from t where x in (select 1) order  by 1 desc", True),
    ("SELECT a FROM (SELECT a FROM t ORDER BY a)", False),
    ("SELECT a, RANK() OVER (ORDER BY b) FROM t", False),
    ("SELECT 'order by' FROM t", False),
])
def test_order_by_so_na_consulta_principal(consulta, esperado):
    assert gerador._ordena_no_fim(consulta) is esperado


# ---------- Questões, com o modelo falso ----------

def modelo_falso(monkeypatch, respostas):
    """respostas: função (prompt, esquema) -> dict, no lugar do Ollama."""
    chamadas = []

    def falso(prompt, esquema):
        chamadas.append(esquema)
        return respostas(prompt, esquema)

    monkeypatch.setattr(gerador, "_chamar_modelo", falso)
    return chamadas


def test_assinalar_embaralha_e_marca_a_certa(monkeypatch):
    modelo_falso(monkeypatch, lambda p, e: {
        "enunciado": "O que o WHERE faz?", "resposta_correta": "Filtra linhas",
        "explicacao": "Porque sim.", "alternativas_erradas": ["Agrupa", "Ordena", "Junta tabelas"]})
    q = gerador._questao_assinalar("trecho", [], set())
    assert q["alternativas"][q["correta"]] == "Filtra linhas"
    assert sorted(q["alternativas"]) == sorted(["Filtra linhas", "Agrupa", "Ordena", "Junta tabelas"])


def test_assinalar_rejeita_alternativas_ruins(monkeypatch):
    modelo_falso(monkeypatch, lambda p, e: {
        "enunciado": "?", "resposta_correta": "A", "explicacao": "", "alternativas_erradas": ["b", "c", "d"]})
    assert gerador._questao_assinalar("trecho", [], set()) is None


SQL_MODELO = {
    "enunciado": "ideia",
    "tabelas": "CREATE TABLE p (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT, preco REAL);",
    "dados": ["INSERT INTO p (nome, preco) VALUES ('a', 10), ('b', 50);",
              "INSERT INTO p (nome, preco) VALUES ('c', 70), ('d', 5);",
              "INSERT INTO p (nome, preco) VALUES ('e', 1);"],
    "solucao": "SELECT nome FROM p WHERE preco > 20",
}


def test_sql_completo_com_prova_real(monkeypatch):
    def respostas(prompt, esquema):
        if esquema is gerador.ESQUEMA_SQL:
            return SQL_MODELO
        if esquema is gerador.ESQUEMA_ENUNCIADO:
            return {"enunciado": "Liste o nome dos produtos com preço acima de 20."}
        return {"consulta": "SELECT nome FROM p WHERE preco >= 21"}  # o modelo resolvendo "às cegas"
    modelo_falso(monkeypatch, respostas)
    q = gerador._questao_sql("trecho", [], set())
    assert q["enunciado"] == "Liste o nome dos produtos com preço acima de 20."
    assert len(q["testes"]) == 3
    assert q["testes"][0]["esperado"]["linhas"]  # o exemplo mostrado tem resultado
    assert q["testes"][0]["ordenado"] is False
    assert "solucao" not in q and "chave" in q  # o gabarito não vai para a página


def test_sql_descartada_quando_a_prova_real_falha(monkeypatch):
    def respostas(prompt, esquema):
        if esquema is gerador.ESQUEMA_SQL:
            return SQL_MODELO
        if esquema is gerador.ESQUEMA_ENUNCIADO:
            return {"enunciado": "Enunciado ambíguo."}
        return {"consulta": "SELECT nome FROM p"}
    modelo_falso(monkeypatch, respostas)
    assert gerador._questao_sql("trecho", [], set()) is None


def test_gerar_repoe_falhas_e_avisa_antes_do_modo_ampliado(monkeypatch):
    enunciados = iter(["Para que serve a cláusula HAVING?", "Qual a diferença entre INNER e LEFT JOIN?",
                       "O que COUNT(*) devolve numa tabela vazia?", "Quando usar DISTINCT?"])

    def criar(trecho, feitas, usadas, livre=False):
        if not livre:
            return None  # o material "normal" não rende nada
        return {"tipo": "assinalar", "enunciado": next(enunciados)}

    monkeypatch.setattr(gerador, "_questao_assinalar", criar)
    eventos = list(gerador.gerar_questoes(["texto " * 2000], 2, 0))
    avisos = [e for e in eventos if e["tipo"] == "aviso"]
    assert len(avisos) == 1 and "assunto geral" in avisos[0]["mensagem"]
    assert eventos[-1]["prontas"] == 2


def test_gerar_para_quando_nada_funciona(monkeypatch):
    monkeypatch.setattr(gerador, "_questao_sql", lambda *a, **k: None)
    monkeypatch.setattr(gerador, "_questao_assinalar", lambda *a, **k: None)
    eventos = list(gerador.gerar_questoes(["texto " * 2000], 3, 2))
    assert eventos[-1]["prontas"] == 0  # terminou (não ficou em laço infinito)


def test_erro_do_ollama_interrompe_a_geracao(monkeypatch):
    def quebra(*a, **k):
        raise gerador.ErroModelo("Ollama fechado")
    monkeypatch.setattr(gerador, "_questao_assinalar", quebra)
    with pytest.raises(gerador.ErroModelo):
        list(gerador.gerar_questoes(["texto " * 2000], 1, 0))


def test_resposta_estranha_do_modelo_e_so_uma_tentativa_perdida(monkeypatch):
    modelo_falso(monkeypatch, lambda p, e: {"enunciado": 123, "resposta_correta": None})
    eventos = list(gerador.gerar_questoes(["texto " * 2000], 1, 0))
    assert eventos[-1]["prontas"] == 0
