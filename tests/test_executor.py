"""Correção das respostas: função Python e consulta SQL, rodando no processo isolado."""

import os

from executor import executar, executar_sql


def passou_python(codigo, testes):
    return [r["passou"] for r in executar(codigo, "f", testes)["resultados"]]


# ---------- Python ----------

def test_python_resposta_certa_e_errada():
    testes = [{"entrada": 2, "saida": 4}, {"entrada": 3, "saida": 6}]
    assert passou_python("def f(x): return x * 2", testes) == [True, True]
    assert passou_python("def f(x): return x + 2", testes) == [True, False]


def test_python_tupla_vale_como_lista_e_float_aproximado():
    assert passou_python("def f(x): return (x, x)", [{"entrada": 1, "saida": [1, 1]}]) == [True]
    assert passou_python("def f(x): return 0.1 + 0.2", [{"entrada": 0, "saida": 0.3}]) == [True]


def test_python_bool_nao_vale_como_int():
    assert passou_python("def f(x): return 1", [{"entrada": 0, "saida": True}]) == [False]
    assert passou_python("def f(x): return True", [{"entrada": 0, "saida": 1}]) == [False]


def test_python_funcao_nao_encontrada_e_erro_de_sintaxe():
    assert "não foi encontrada" in executar("def g(x): return 1", "f", [{"entrada": 0, "saida": 1}])["erro"]
    assert "SyntaxError" in executar("def f(x) return", "f", [{"entrada": 0, "saida": 1}])["erro"]


def test_python_laco_infinito_tem_limite_de_tempo():
    res = executar("def f(x):\n    while True: pass", "f", [{"entrada": 0, "saida": 1}])
    assert "Tempo esgotado" in res["erro"]
    assert res["resultados"][0]["passou"] is False


def test_python_prints_nao_atrapalham_o_resultado():
    codigo = "import sys\ndef f(x):\n    print('oi')\n    sys.__stdout__.write('lixo{')\n    return x"
    res = executar(codigo, "f", [{"entrada": 5, "saida": 5}])
    assert res["resultados"][0]["passou"] is True
    assert "oi" in res["prints"]


def test_python_nan_e_sys_exit_viram_erro_legivel():
    assert executar("def f(x): return float('nan')", "f", [{"entrada": 0, "saida": 1}])["resultados"][0]["obtido"] == "nan"
    erro = executar("import sys\ndef f(x): sys.exit(1)", "f", [{"entrada": 0, "saida": 1}])["resultados"][0]["erro"]
    assert "return" in erro


def test_python_operacoes_perigosas_sao_bloqueadas(tmp_path):
    arquivo = tmp_path / "x.txt"
    for codigo in ["import os\ndef f(x): return os.system('echo oi')",
                   f"def f(x):\n    open(r'{arquivo}', 'w').write('a')\n    return 1",
                   "import socket\ndef f(x): return socket.create_connection(('example.com', 80))"]:
        r = executar(codigo, "f", [{"entrada": 0, "saida": 1}])["resultados"][0]
        assert r["passou"] is False and "bloquead" in r["erro"], codigo
    assert not arquivo.exists()


def test_python_entrada_nao_e_alterada_entre_testes():
    codigo = "def f(x):\n    x.append(1)\n    return len(x)"
    testes = [{"entrada": [], "saida": 1}, {"entrada": [], "saida": 1}]
    assert passou_python(codigo, testes) == [True, True]


# ---------- SQL ----------

ESQUEMA = "CREATE TABLE p (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT, preco REAL);"
DADOS = "INSERT INTO p (nome, preco) VALUES ('a', 1), ('b', 1.5), ('c', 3);"


def passou_sql(consulta, linhas, colunas=1, ordenado=False):
    esperado = {"colunas": [f"c{i}" for i in range(colunas)], "linhas": linhas}
    res = executar_sql(consulta, ESQUEMA, [{"dados": DADOS, "esperado": esperado, "ordenado": ordenado}])
    return res["resultados"][0]


def test_sql_resposta_certa_ignora_nome_da_coluna_e_ordem():
    assert passou_sql("SELECT nome AS qualquer FROM p WHERE preco > 1", [["c"], ["b"]])["passou"]
    assert not passou_sql("SELECT nome FROM p", [["c"], ["b"]])["passou"]


def test_sql_ordem_conta_quando_o_gabarito_ordena():
    assert passou_sql("SELECT nome FROM p ORDER BY preco DESC", [["c"], ["b"], ["a"]], ordenado=True)["passou"]
    assert not passou_sql("SELECT nome FROM p ORDER BY preco", [["c"], ["b"], ["a"]], ordenado=True)["passou"]


def test_sql_inteiro_e_float_iguais_valem_o_mesmo():
    assert passou_sql("SELECT preco * 1.0 FROM p", [[3], [1], [1.5]])["passou"]


def test_sql_resultado_vazio_confere_quantidade_de_colunas():
    assert passou_sql("SELECT nome FROM p WHERE 0", [])["passou"]
    assert not passou_sql("SELECT nome, preco FROM p WHERE 0", [])["passou"]


def test_sql_uma_consulta_so_e_erros_legiveis():
    assert "apenas uma consulta" in passou_sql("SELECT 1; SELECT 2", [[1]])["erro"]
    assert "syntax error" in passou_sql("SELEC nome FROM p", [[1]])["erro"]
    assert executar_sql("  ;", ESQUEMA, [{"dados": DADOS, "esperado": None}])["erro"] == "Escreva uma consulta SQL."


def test_sql_bloqueia_attach_e_valores_gigantes(tmp_path):
    banco = tmp_path / "lixo.db"
    res = executar_sql("SELECT 1", ESQUEMA + f"ATTACH '{banco}' AS l;", [{"dados": DADOS, "esperado": None}])
    assert "not authorized" in res["resultados"][0]["erro"]
    assert not banco.exists()
    assert "grande demais" in passou_sql("SELECT randomblob(100000000)", [[1]])["erro"]


def test_sql_infinito_nao_quebra_o_json():
    r = passou_sql("SELECT 1e999", [[1]])
    assert r["passou"] is False and r["obtido"]["linhas"] == [["inf"]]


def test_sql_geracao_mostra_tabelas_e_detecta_empates():
    testes = [{"dados": "INSERT INTO p (nome, preco) VALUES ('a', 2), ('b', 2), ('c', 1);", "esperado": None, "ordenado": True},
              {"dados": "INSERT INTO p (nome, preco) VALUES ('a', 3), ('b', 2), ('c', 1);", "esperado": None, "ordenado": True}]
    res = executar_sql("SELECT nome FROM p ORDER BY preco DESC", ESQUEMA, testes, gerando=True)["resultados"]
    assert [t["nome"] for t in res[0]["tabelas"]] == ["p"]  # sem a tabela interna sqlite_sequence
    assert res[0]["instavel"] is True    # 'a' e 'b' empatam em 2: a ordem entre eles é arbitrária
    assert res[1]["instavel"] is False


def test_nenhum_arquivo_sobra_na_pasta():
    assert not any(os.path.exists(n) for n in ("x.txt", "lixo.db"))
