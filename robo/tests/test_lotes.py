import csv
import io
import logging
import pytest
from modules.lotes import (
    normalizar_valor,
    validar_e_formatar_cnpj,
    normalizar_vencimento,
    avaliar_linha_lote,
    _processar_linhas_com_break,
)


@pytest.mark.parametrize(
    "entrada,esperado",
    [
        ("1.250,00", 1250.00),
        ("R$ 12.500,00", 12500.00),
        ("830.40", 830.40),
        ("450,9", 450.90),
        ("  R$ 99,95 ", 99.95),
        ("", None),
        ("abc", None),
        ("nan", None),
        ("inf", None),
        (None, None),
    ],
)
def test_normalizar_valor(entrada, esperado):
    assert normalizar_valor(entrada) == esperado


@pytest.mark.parametrize(
    "entrada,valido_esperado,saida_esperada",
    [
        ("11222333000181", True, "11.222.333/0001-81"),
        (" 11.222.333/0001-81 ", True, "11.222.333/0001-81"),
        ("11.222.333/0001-82", False, "11.222.333/0001-82"),
        ("11111111111111", False, "11111111111111"),
        ("12345", False, "12345"),
    ],
)
def test_validar_e_formatar_cnpj(entrada, valido_esperado, saida_esperada):
    valido, formatado = validar_e_formatar_cnpj(entrada)
    assert valido is valido_esperado
    assert formatado == saida_esperada


@pytest.mark.parametrize(
    "entrada,esperado",
    [
        ("25/12/2026", "25/12/2026"),
        ("2026-12-25", "25/12/2026"),
        (" 01/05/2026 ", "01/05/2026"),
        ("31/02/2026", None),
        ("invalido", None),
    ],
)
def test_normalizar_vencimento(entrada, esperado):
    assert normalizar_vencimento(entrada) == esperado


def test_avaliar_linha_regras_negocio():
    categorias = {"11.222.333/0001-81": "Marketing", "45.997.418/0001-53": "Tecnologia"}

    res_erro = avaliar_linha_lote(
        {"id_pagamento": "1", "cnpj_fornecedor": "11222333000181", "valor": "0,00", "vencimento": "10/10/2026"},
        categorias,
        10000.0,
        5000.0,
    )
    assert res_erro["status"] == "ERRO_CRITICO"

    res_cnpj = avaliar_linha_lote(
        {"id_pagamento": "2", "cnpj_fornecedor": "11222333000199", "valor": "100,00", "vencimento": "10/10/2026"},
        categorias,
        10000.0,
        5000.0,
    )
    assert res_cnpj["status"] == "REJEITADO_CADASTRO"

    res_alcada = avaliar_linha_lote(
        {"id_pagamento": "3", "cnpj_fornecedor": "45997418000153", "valor": "12000,00", "vencimento": "10/10/2026"},
        categorias,
        10000.0,
        5000.0,
    )
    assert res_alcada["status"] == "AUDITORIA"

    res_mkt = avaliar_linha_lote(
        {"id_pagamento": "4", "cnpj_fornecedor": "11222333000181", "valor": "6000,00", "vencimento": "10/10/2026"},
        categorias,
        10000.0,
        5000.0,
    )
    assert res_mkt["status"] == "AUDITORIA"

    res_nao_cadastrado = avaliar_linha_lote(
        {"id_pagamento": "5", "cnpj_fornecedor": "33000167000101", "valor": "7500,00", "vencimento": "10/10/2026"},
        categorias,
        10000.0,
        5000.0,
    )
    assert res_nao_cadastrado["status"] == "APROVADO"

    res_ok = avaliar_linha_lote(
        {"id_pagamento": "6", "cnpj_fornecedor": "11222333000181", "valor": "4500,00", "vencimento": "2026-10-10"},
        categorias,
        10000.0,
        5000.0,
    )
    assert res_ok["status"] == "APROVADO"
    assert res_ok["vencimento"] == "10/10/2026"


def test_break_em_erro_critico_marca_restante_nao_processado():
    conteudo_csv = (
        "id_pagamento;cnpj_fornecedor;valor;vencimento\n"
        "P1;11222333000181;500,00;10/10/2026\n"
        "P2;11222333000181;-10,00;10/10/2026\n"
        "P3;11222333000181;200,00;10/10/2026\n"
    )
    leitor = csv.DictReader(io.StringIO(conteudo_csv), delimiter=";")
    logger = logging.getLogger("test_lotes")

    resultados = _processar_linhas_com_break(leitor, "lote_teste", {}, 10000.0, 5000.0, logger)

    assert [r["status"] for r in resultados] == ["APROVADO", "ERRO_CRITICO", "NAO_PROCESSADO"]
    assert resultados[2]["cnpj"] == ""
    assert resultados[2]["valor"] == ""

