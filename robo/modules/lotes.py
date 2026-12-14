import csv
import logging
import math
import re
from datetime import datetime
from pathlib import Path
import pandas as pd
from config.settings import Config


def normalizar_valor(valor_bruto: str | None) -> float | None:
    if valor_bruto is None:
        return None
    texto = valor_bruto.strip().replace("R$", "").strip()
    if not texto:
        return None

    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")

    try:
        numero = float(texto)
    except ValueError:
        return None

    if not math.isfinite(numero):
        return None
    return round(numero, 2)


def _calcular_digito_cnpj(cnpj_parcial: str, pesos: list[int]) -> str:
    soma = sum(int(digito) * peso for digito, peso in zip(cnpj_parcial, pesos))
    resto = soma % 11
    return "0" if resto < 2 else str(11 - resto)


def validar_e_formatar_cnpj(cnpj_bruto: str | None) -> tuple[bool, str]:
    if cnpj_bruto is None:
        return False, ""
    limpo = cnpj_bruto.strip()
    digitos = re.sub(r"\D", "", limpo)

    if len(digitos) != 14 or len(set(digitos)) == 1:
        return False, limpo

    pesos_primeiro = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    pesos_segundo = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]

    dv1 = _calcular_digito_cnpj(digitos[:12], pesos_primeiro)
    dv2 = _calcular_digito_cnpj(digitos[:12] + dv1, pesos_segundo)

    if digitos[-2:] != dv1 + dv2:
        return False, limpo

    formatado = f"{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:]}"
    return True, formatado


def normalizar_vencimento(data_bruta: str | None) -> str | None:
    if data_bruta is None:
        return None
    texto = data_bruta.strip()
    for formato in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            data_obj = datetime.strptime(texto, formato)
            return data_obj.strftime("%d/%m/%Y")
        except ValueError:
            continue
    return None


def _montar_resultado_linha(
    id_pagamento: str,
    status: str,
    cnpj: str = "",
    valor: str = "",
    vencimento: str = "",
) -> dict[str, str]:
    return {
        "id_pagamento": id_pagamento,
        "cnpj": cnpj,
        "valor": valor,
        "vencimento": vencimento,
        "status": status,
    }


def avaliar_linha_lote(
    linha: dict[str, str | None],
    categorias_fornecedores: dict[str, str],
    limite_alcada: float,
    limite_marketing: float,
) -> dict[str, str]:
    id_pagamento = (linha.get("id_pagamento") or "").strip()
    cnpj_original = (linha.get("cnpj_fornecedor") or "").strip()
    valor = normalizar_valor(linha.get("valor"))
    vencimento = normalizar_vencimento(linha.get("vencimento")) or ""

    if valor is None or valor <= 0:
        return _montar_resultado_linha(id_pagamento, "ERRO_CRITICO")

    valor_formatado = f"{valor:.2f}"
    cnpj_valido, cnpj_saida = validar_e_formatar_cnpj(cnpj_original)

    if not cnpj_valido:
        return _montar_resultado_linha(
            id_pagamento, "REJEITADO_CADASTRO", cnpj_saida, valor_formatado, vencimento
        )

    if valor > limite_alcada:
        return _montar_resultado_linha(
            id_pagamento, "AUDITORIA", cnpj_saida, valor_formatado, vencimento
        )

    categoria = categorias_fornecedores.get(cnpj_saida, "").strip().lower()
    if categoria == "marketing" and valor > limite_marketing:
        return _montar_resultado_linha(
            id_pagamento, "AUDITORIA", cnpj_saida, valor_formatado, vencimento
        )

    return _montar_resultado_linha(
        id_pagamento, "APROVADO", cnpj_saida, valor_formatado, vencimento
    )


def _carregar_categorias_fornecedores(caminho_excel: Path, logger: logging.Logger) -> dict[str, str]:
    if not caminho_excel.exists():
        logger.error(f"Arquivo de fornecedores não encontrado: {caminho_excel}")
        return {}

    dataframe = pd.read_excel(caminho_excel)
    colunas = {col.strip().lower(): col for col in dataframe.columns}
    col_doc = colunas.get("cnpj") or colunas.get("documento")
    col_cat = colunas.get("categoria")

    if not col_doc or not col_cat:
        logger.error("Colunas esperadas não encontradas em fornecedores.xlsx")
        return {}

    mapa: dict[str, str] = {}
    for _, registro in dataframe.iterrows():
        valido, cnpj_formatado = validar_e_formatar_cnpj(str(registro[col_doc]))
        if valido:
            mapa[cnpj_formatado] = str(registro[col_cat]).strip()
    return mapa


def _registrar_log_avaliacao(nome_lote: str, avaliacao: dict[str, str], logger: logging.Logger) -> None:
    status = avaliacao["status"]
    id_pag = avaliacao["id_pagamento"]
    if status == "ERRO_CRITICO":
        logger.error(f"[{nome_lote}] Erro crítico no ID {id_pag}. Interrompendo lote.")
        return
    if status in ("AUDITORIA", "REJEITADO_CADASTRO"):
        logger.warning(f"[{nome_lote}] ID {id_pag} marcado como {status}.")
        return
    logger.info(f"[{nome_lote}] ID {id_pag} processado: {status}.")


def _processar_linhas_com_break(
    leitor: csv.DictReader,
    nome_lote: str,
    categorias: dict[str, str],
    limite_alcada: float,
    limite_marketing: float,
    logger: logging.Logger,
) -> list[dict[str, str]]:
    resultados: list[dict[str, str]] = []
    for linha in leitor:
        avaliacao = avaliar_linha_lote(linha, categorias, limite_alcada, limite_marketing)
        avaliacao["lote"] = nome_lote
        resultados.append(avaliacao)
        _registrar_log_avaliacao(nome_lote, avaliacao, logger)

        if avaliacao["status"] == "ERRO_CRITICO":
            break

    for linha_restante in leitor:
        id_restante = (linha_restante.get("id_pagamento") or "").strip()
        nao_processado = _montar_resultado_linha(id_restante, "NAO_PROCESSADO")
        nao_processado["lote"] = nome_lote
        resultados.append(nao_processado)

    return resultados


def _processar_arquivo_lote(
    caminho_lote: Path,
    categorias: dict[str, str],
    configuracao: Config,
    logger: logging.Logger,
) -> list[dict[str, str]]:
    nome_lote = caminho_lote.stem
    try:
        with open(caminho_lote, mode="r", encoding="utf-8") as arquivo:
            leitor = csv.DictReader(arquivo, delimiter=";")
            return _processar_linhas_com_break(
                leitor,
                nome_lote,
                categorias,
                configuracao.LIMITE_ALCADA,
                configuracao.LIMITE_MARKETING,
                logger,
            )
    except (OSError, csv.Error) as erro:
        logger.error(f"Falha ao ler arquivo {caminho_lote}: {erro}")
        return []
    finally:
        logger.info(f"Tentativa de leitura finalizada para o arquivo {caminho_lote.name}.")


def processar_lotes(configuracao: Config, logger: logging.Logger) -> list[dict[str, str]]:
    caminho_fornecedores = configuracao.DADOS_DIR / "fornecedores.xlsx"
    categorias = _carregar_categorias_fornecedores(caminho_fornecedores, logger)

    arquivos_lotes = [
        configuracao.DADOS_DIR / "lotes" / "lote_01.csv",
        configuracao.DADOS_DIR / "lotes" / "lote_02.csv",
        configuracao.DADOS_DIR / "lotes" / "lote_03.csv",
    ]

    todos_resultados: list[dict[str, str]] = []
    for caminho in arquivos_lotes:
        todos_resultados.extend(_processar_arquivo_lote(caminho, categorias, configuracao, logger))

    configuracao.SAIDA_DIR.mkdir(parents=True, exist_ok=True)
    caminho_saida = configuracao.SAIDA_DIR / "lote_resultado.csv"
    colunas_saida = ["lote", "id_pagamento", "cnpj", "valor", "vencimento", "status"]

    with open(caminho_saida, mode="w", encoding="utf-8", newline="") as arquivo_saida:
        escritor = csv.DictWriter(arquivo_saida, fieldnames=colunas_saida)
        escritor.writeheader()
        escritor.writerows(todos_resultados)

    logger.info(f"Arquivo gerado com sucesso: {caminho_saida} ({len(todos_resultados)} linhas).")
    return todos_resultados

