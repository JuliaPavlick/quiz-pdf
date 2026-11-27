import sys
from pathlib import Path

import pytest

# Deixa importar app, gerador e executor da pasta do projeto
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def pdf_com_texto(linhas: list[str]) -> bytes:
    """Monta um PDF mínimo (uma página, fonte Helvetica) com as linhas de texto dadas."""
    texto = "BT /F1 11 Tf 50 780 Td 14 TL " + " ".join(
        "(" + l.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") '" for l in linhas) + " ET"
    objetos = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(texto) + texto.encode("latin-1") + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = b"%PDF-1.4\n"
    posicoes = []
    for i, obj in enumerate(objetos, start=1):
        posicoes.append(len(pdf))
        pdf += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % p for p in posicoes)
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objetos) + 1, xref)
    return pdf


@pytest.fixture
def pdf_estudo() -> bytes:
    linhas = [f"Linha {i}: a clausula WHERE filtra linhas e o GROUP BY agrupa os resultados da consulta."
              for i in range(12)]
    return pdf_com_texto(linhas)
