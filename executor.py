"""Roda as respostas (função Python ou consulta SQL) num processo separado, contra os casos de teste.

O processo separado tem limite de tempo e um "porteiro" (audit hook) que bloqueia as operações
perigosas: rodar programas, abrir conexões de rede, gravar ou apagar arquivos. Isso vale tanto para
o código digitado na página quanto para as soluções que o modelo escreve durante a geração.
Não é uma caixa de areia perfeita, mas impede os estragos óbvios.
"""

import json
import subprocess
import sys

TEMPO_LIMITE = 5  # segundos para rodar todos os testes
MARCA = "\x00@@RESULTADO@@\x00"  # o resultado vem depois desta marca, mesmo que o código escreva na saída

# Trecho comum aos dois rodadores
COMUM = r'''
import json, math, sys

MARCA = "\x00@@RESULTADO@@\x00"
_saida_real = sys.stdout

def responder(resposta):
    _saida_real.write(MARCA + json.dumps(limpar(resposta), default=str))
    _saida_real.flush()

def limpar(v):
    """NaN e infinito não existem em JSON: viram texto."""
    if isinstance(v, float) and not math.isfinite(v):
        return str(v)
    if isinstance(v, list):
        return [limpar(x) for x in v]
    if isinstance(v, dict):
        return {k: limpar(x) for k, x in v.items()}
    return v

BLOQUEADOS = ("os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.startfile", "os.fork", "os.kill",
              "subprocess.Popen", "socket.connect", "socket.bind", "socket.getaddrinfo", "os.remove", "os.unlink",
              "os.rmdir", "os.rename", "os.replace", "os.mkdir", "os.chmod", "shutil.rmtree", "shutil.move",
              "shutil.copyfile", "ctypes.dlopen", "ctypes.dlsym", "winreg", "sqlite3.enable_load_extension",
              "urllib.Request", "http.client.connect", "webbrowser.open")

def porteiro(evento, args):
    if evento.startswith(BLOQUEADOS):
        raise PermissionError(f"Operação bloqueada neste ambiente de prática: {evento}")
    if evento == "open" and len(args) > 1 and isinstance(args[1], str) and any(c in args[1] for c in "wax+"):
        raise PermissionError("Gravar arquivos está bloqueado neste ambiente de prática.")

def ligar_porteiro():
    sys.addaudithook(porteiro)
'''

# ---------- Python ----------

RODADOR = COMUM + r'''
import contextlib, copy, io

def normalizar(v):
    return json.loads(json.dumps(limpar(v), default=str))  # tuplas viram listas, como no JSON dos testes

def iguais(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b  # True não vale como 1, nem o contrário
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-9)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(iguais(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(iguais(a[k], b[k]) for k in a)
    return a == b

def erro_de(e):
    if isinstance(e, SystemExit):
        return "O código chamou exit()/sys.exit(); a função deve devolver o valor com return."
    return f"{type(e).__name__}: {e}"

dados = json.load(sys.stdin)
ligar_porteiro()
saida_print = io.StringIO()
resposta = {"erro": None, "resultados": [], "prints": ""}
sys.setrecursionlimit(3000)
with contextlib.redirect_stdout(saida_print):
    ambiente = {"__name__": "__aluno__"}
    funcao = None
    try:
        exec(compile(dados["codigo"], "<seu código>", "exec"), ambiente)
        funcao = ambiente.get(dados["funcao"])
        if not callable(funcao):
            resposta["erro"] = f"A função {dados['funcao']} não foi encontrada no código."
            funcao = None
    except (Exception, SystemExit) as e:
        resposta["erro"] = erro_de(e)

    for teste in dados["testes"]:
        r = {"entrada": teste["entrada"], "esperado": teste["saida"], "obtido": None, "passou": False, "erro": None}
        if funcao is not None:
            try:
                obtido = normalizar(funcao(copy.deepcopy(teste["entrada"])))
                r["obtido"] = obtido
                r["passou"] = iguais(obtido, teste["saida"])
            except (Exception, SystemExit) as e:
                r["erro"] = erro_de(e)
        resposta["resultados"].append(r)

resposta["prints"] = saida_print.getvalue()[-2000:]
responder(resposta)
'''

# ---------- SQL ----------

# Cada caso de teste é um conjunto de dados diferente nas mesmas tabelas. A consulta roda num banco
# SQLite em memória, criado do zero para cada caso, e o resultado é comparado com o esperado.
RODADOR_SQL = COMUM + r'''
import sqlite3

MAX_LINHAS = 1000
TABELAS = "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid"

def valor(v):
    if isinstance(v, float):
        if not math.isfinite(v):
            return str(v)
        v = round(v, 6)
        return int(v) if v.is_integer() else v  # 2.0 e 2 contam como o mesmo valor
    if isinstance(v, bytes):
        return "0x" + v[:64].hex()
    return v

def normalizar(linhas):
    return [[valor(v) for v in linha] for linha in linhas]

def chave(linha):
    # Ordena por (tipo, valor), para comparar sem depender da ordem das linhas
    return [(0, "") if v is None else (1, v) if isinstance(v, (int, float)) else (2, str(v)) for v in linha]

def iguais(obtido, esperado, ordenado):
    if len(obtido) != len(esperado) or any(len(l) != len(e) for l, e in zip(obtido, esperado)):
        return False
    if ordenado:
        return obtido == esperado
    return sorted(obtido, key=chave) == sorted(esperado, key=chave)

def proibir_attach(acao, *_):
    # ATTACH criaria ou abriria arquivos de banco no disco
    return sqlite3.SQLITE_DENY if acao == sqlite3.SQLITE_ATTACH else sqlite3.SQLITE_OK

def novo_banco():
    banco = sqlite3.connect(":memory:")
    banco.set_authorizer(proibir_attach)
    banco.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)  # nenhum texto ou blob gigante
    return banco

def montar(esquema, roteiro, invertido=False):
    banco = novo_banco()
    banco.executescript(esquema)
    banco.executescript(roteiro)
    if invertido:
        # Mesmo conteúdo, mas cada tabela guardada na ordem inversa, para expor empates na ordenação
        for (nome,) in banco.execute(TABELAS).fetchall():
            banco.executescript(
                f'CREATE TABLE "_inv" AS SELECT * FROM "{nome}" ORDER BY rowid DESC;'
                f'DROP TABLE "{nome}";'
                f'ALTER TABLE "_inv" RENAME TO "{nome}";')
    return banco

def rodar(banco, consulta):
    cur = banco.execute(consulta)
    colunas = [c[0] for c in cur.description] if cur.description else []
    return colunas, normalizar(cur.fetchmany(MAX_LINHAS + 1))

dados = json.load(sys.stdin)
ligar_porteiro()
resposta = {"erro": None, "resultados": []}
for teste in dados["testes"]:
    r = {"esperado": teste.get("esperado"), "obtido": None, "passou": False, "erro": None, "tabelas": None}
    try:
        banco = montar(dados["esquema"], teste["dados"])
        if dados.get("mostrar_tabelas"):
            r["tabelas"] = []
            for (nome,) in banco.execute(TABELAS).fetchall():
                cur = banco.execute(f'SELECT * FROM "{nome}" LIMIT 50')
                r["tabelas"].append({"nome": nome, "colunas": [c[0] for c in cur.description],
                                     "linhas": normalizar(cur.fetchall())})
    except Exception as e:
        r["erro"] = f"Erro ao montar os dados do teste: {e}"
        resposta["resultados"].append(r)
        continue
    try:
        colunas, linhas = rodar(banco, dados["consulta"])
        if len(linhas) > MAX_LINHAS:
            r["erro"] = f"A consulta devolveu mais de {MAX_LINHAS} linhas."
            linhas = linhas[:MAX_LINHAS]
        r["obtido"] = {"colunas": colunas, "linhas": linhas}
        esperado = r["esperado"]
        if esperado is not None:
            r["passou"] = (not r["erro"] and bool(colunas) and len(colunas) == len(esperado["colunas"])
                           and iguais(linhas, esperado["linhas"], teste.get("ordenado", False)))
        elif dados.get("verificar_empates"):
            # Roda de novo com as tabelas guardadas na ordem inversa. Se o resultado mudar,
            # ele depende de empates na ordenação (ou de LIMIT sem ORDER BY) e não serve como gabarito.
            _, linhas2 = rodar(montar(dados["esquema"], teste["dados"], invertido=True), dados["consulta"])
            r["instavel"] = not iguais(linhas2, linhas, teste.get("ordenado", False))
    except (sqlite3.Warning, sqlite3.ProgrammingError) as e:
        r["erro"] = ("Escreva apenas uma consulta (um único comando SQL)." if "one statement" in str(e)
                     else f"{type(e).__name__}: {e}")
    except sqlite3.DatabaseError as e:
        msg = str(e)
        if "not authorized" in msg:
            msg = "ATTACH não é permitido aqui."
        elif "too big" in msg:
            msg = "A consulta gerou um valor grande demais."
        r["erro"] = f"{type(e).__name__}: {msg}"
    except Exception as e:
        r["erro"] = f"{type(e).__name__}: {e}"
    resposta["resultados"].append(r)
responder(resposta)
'''


def _rodar(programa: str, entrada: dict) -> tuple[dict | None, str]:
    """Roda o programa num processo Python isolado. Devolve (resultado, mensagem de erro)."""
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-c", programa],
            input=json.dumps(entrada), capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=TEMPO_LIMITE,
        )
    except subprocess.TimeoutExpired:
        return None, f"Tempo esgotado: passou de {TEMPO_LIMITE} segundos (laço infinito ou consulta pesada demais?)."
    if MARCA in proc.stdout:
        try:
            return json.loads(proc.stdout.rsplit(MARCA, 1)[1]), ""
        except json.JSONDecodeError:
            pass
    erro = proc.stderr.strip().splitlines()[-1:] or ["o processo terminou sem resposta"]
    return None, "A execução foi interrompida antes de terminar os testes: " + erro[0][:500]


def executar(codigo: str, funcao: str, testes: list[dict]) -> dict:
    resultado, erro = _rodar(RODADOR, {"codigo": codigo, "funcao": funcao, "testes": testes})
    return resultado or {
        "erro": erro, "prints": "",
        "resultados": [{"entrada": t.get("entrada"), "esperado": t.get("saida"), "obtido": None,
                        "passou": False, "erro": None} for t in testes],
    }


def executar_sql(consulta: str, esquema: str, testes: list[dict], gerando: bool = False) -> dict:
    """testes: [{"dados": "INSERT ...", "esperado": {"colunas", "linhas"} ou None, "ordenado": bool}]"""
    def falha(msg):
        return {"erro": msg, "resultados": [{"esperado": t.get("esperado"), "obtido": None, "passou": False,
                                             "erro": None, "tabelas": None} for t in testes]}

    consulta = str(consulta).strip().rstrip(";").strip()
    if not consulta:
        return falha("Escreva uma consulta SQL.")
    resultado, erro = _rodar(RODADOR_SQL, {"consulta": consulta, "esquema": esquema, "testes": testes,
                                           "mostrar_tabelas": gerando, "verificar_empates": gerando})
    return resultado or falha(erro)
