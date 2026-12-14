import asyncio
import logging
import re
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
from pypdf import PdfReader

from config.settings import Config
from modules.logger import mascarar_email
from modules.lotes import normalizar_vencimento, validar_e_formatar_cnpj

CAMPOS_OBRIGATORIOS = ("numero", "documento", "emissao", "vencimento", "valor_original", "email_contato")


def _normalizar_documento(documento_bruto: str | None) -> str:
    if not documento_bruto:
        return ""
    digitos = re.sub(r"\D", "", documento_bruto.strip())
    if len(digitos) == 14:
        valido, formatado = validar_e_formatar_cnpj(digitos)
        return formatado if valido else ""
    if len(digitos) == 9:
        return digitos
    return ""


def _parse_valor_internacional(valor_texto: str) -> float | None:
    limpo = re.sub(r"[R$USD\s]", "", valor_texto, flags=re.IGNORECASE).strip()
    if not limpo:
        return None

    if "," in limpo and "." in limpo:
        limpo = limpo.replace(".", "").replace(",", ".") if limpo.rfind(",") > limpo.rfind(".") else limpo.replace(",", "")
    elif "," in limpo:
        limpo = limpo.replace(",", ".")

    try:
        return round(float(limpo), 2)
    except ValueError:
        return None


def _extrair_texto_pdf(caminho_pdf: Path) -> str | None:
    try:
        leitor = PdfReader(str(caminho_pdf))
        paginas = [pagina.extract_text() or "" for pagina in leitor.pages]
        texto = "\n".join(paginas).strip()
        return texto if texto else None
    except Exception:
        return None


def _extrair_numero(texto: str) -> str | None:
    match = re.search(r"\b(NF-\d{4}-\d{4})\b", texto)
    return match.group(1) if match else None


def _extrair_documento(texto: str) -> str | None:
    match_cnpj = re.search(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b", texto)
    if match_cnpj:
        return _normalizar_documento(match_cnpj.group(0)) or None

    match_nif = re.search(r"(?:Supplier\s*ID|NIF|Tax\s*ID|Documento)\s*:?\s*(\d{9})\b", texto, flags=re.IGNORECASE)
    if match_nif:
        return _normalizar_documento(match_nif.group(1)) or None

    return None


def _extrair_datas(texto: str) -> tuple[str | None, str | None]:
    match_emissao = re.search(
        r"(?:emiss[aã]o|issue\s*date)\s*:?\s*(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})",
        texto,
        flags=re.IGNORECASE,
    )
    match_venc = re.search(
        r"(?:vencimento|due(?:\s*date)?)\s*:?\s*(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})",
        texto,
        flags=re.IGNORECASE,
    )

    emissao = normalizar_vencimento(match_emissao.group(1)) if match_emissao else None
    vencimento = normalizar_vencimento(match_venc.group(1)) if match_venc else None
    if emissao and vencimento:
        return emissao, vencimento

    todas_datas = re.findall(r"\b(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})\b", texto)
    if not emissao and len(todas_datas) >= 1:
        emissao = normalizar_vencimento(todas_datas[0])
    if not vencimento and len(todas_datas) >= 2:
        vencimento = normalizar_vencimento(todas_datas[1])

    return emissao, vencimento


def _extrair_valor(texto: str) -> float | None:
    padroes = [
        r"(?:valor\s*total|total|amount\s*due)\s*:?\s*(?:R\$|USD|EUR)?\s*([\d.,]+)",
        r"R\$\s*([\d.,]+)",
        r"(?:USD|EUR)\s*([\d.,]+)",
    ]
    for padrao in padroes:
        match = re.search(padrao, texto, flags=re.IGNORECASE)
        if not match:
            continue
        valor = _parse_valor_internacional(match.group(1))
        if valor is not None and valor > 0:
            return valor
    return None


def _extrair_email(texto: str) -> str | None:
    match = re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", texto)
    return match.group(0).lower() if match else None


def _extrair_campos_regex(texto: str) -> dict[str, Any]:
    emissao, vencimento = _extrair_datas(texto)
    return {
        "numero": _extrair_numero(texto),
        "documento": _extrair_documento(texto),
        "emissao": emissao,
        "vencimento": vencimento,
        "valor_original": _extrair_valor(texto),
        "email_contato": _extrair_email(texto),
    }


def _carregar_cadastro_fornecedores(caminho_excel: Path, logger: logging.Logger) -> dict[str, dict[str, str]]:
    if not caminho_excel.exists():
        logger.error(f"Cadastro de fornecedores não encontrado: {caminho_excel}")
        return {}

    dataframe = pd.read_excel(caminho_excel, dtype=str).fillna("")
    colunas = {col.strip().lower(): col for col in dataframe.columns}
    col_doc = colunas.get("cnpj") or colunas.get("documento")
    col_razao = colunas.get("razao_social") or colunas.get("fornecedor") or colunas.get("nome")
    col_cat = colunas.get("categoria")
    col_moeda = colunas.get("moeda")

    if not col_doc or not col_razao:
        logger.error("Colunas obrigatórias ausentes em fornecedores.xlsx")
        return {}

    cadastro: dict[str, dict[str, str]] = {}
    for _, linha in dataframe.iterrows():
        documento_norm = _normalizar_documento(linha[col_doc])
        if not documento_norm:
            continue
        moeda_bruta = linha[col_moeda].strip().upper() if col_moeda else ""
        cadastro[documento_norm] = {
            "razao_social": linha[col_razao].strip(),
            "categoria": linha[col_cat].strip() if col_cat else "",
            "moeda": moeda_bruta or "BRL",
        }
    return cadastro


async def _buscar_uma_cotacao(
    cliente: httpx.AsyncClient,
    url_base: str,
    moeda: str,
    logger: logging.Logger,
) -> tuple[str, float]:
    url = f"{url_base.rstrip('/')}/{moeda}-BRL"
    resposta = await cliente.get(url)
    resposta.raise_for_status()
    dados = resposta.json()
    bid = float(dados[f"{moeda}BRL"]["bid"])
    logger.info(f"Cotação {moeda}-BRL obtida: {bid}")
    return moeda, bid


async def _obter_cotacoes_paralelo(configuracao: Config, logger: logging.Logger) -> dict[str, float]:
    inicio = time.perf_counter()
    cotacoes: dict[str, float] = {"BRL": 1.0}

    try:
        async with httpx.AsyncClient(timeout=configuracao.TIMEOUT_SEGUNDOS) as cliente:
            resultados = await asyncio.gather(
                _buscar_uma_cotacao(cliente, configuracao.API_COTACAO_URL, "USD", logger),
                _buscar_uma_cotacao(cliente, configuracao.API_COTACAO_URL, "EUR", logger),
            )
    except httpx.HTTPError as erro:
        logger.error(f"Falha ao consultar API de cotação ({configuracao.API_COTACAO_URL}): {erro}")
        raise

    for moeda, bid in resultados:
        cotacoes[moeda] = bid

    duracao = time.perf_counter() - inicio
    logger.info(f"Cotações USD e EUR obtidas em paralelo em {duracao:.2f}s.")
    return cotacoes
def _avaliar_anomalias_item(
    item: dict[str, Any],
    contagem_numeros: Counter[str],
    limite_alcada: float,
) -> list[dict[str, str]]:
    anomalias_item: list[dict[str, str]] = []
    arquivo = item["arquivo"]
    numero = item["numero"]

    if contagem_numeros[numero] > 1:
        anomalias_item.append({
            "arquivo": arquivo,
            "tipo": "NUMERO_DUPLICADO",
            "detalhe": f"Numero {numero} aparece em {contagem_numeros[numero]} arquivos.",
        })

    data_emissao = datetime.strptime(item["emissao"], "%d/%m/%Y")
    data_vencimento = datetime.strptime(item["vencimento"], "%d/%m/%Y")
    if data_vencimento < data_emissao:
        anomalias_item.append({
            "arquivo": arquivo,
            "tipo": "VENCIMENTO_ANTES_EMISSAO",
            "detalhe": f"Vencimento ({item['vencimento']}) anterior a emissao ({item['emissao']}).",
        })

    if item["valor_brl"] > limite_alcada:
        anomalias_item.append({
            "arquivo": arquivo,
            "tipo": "VALOR_ACIMA_ALCADA",
            "detalhe": f"Valor BRL {item['valor_brl']:.2f} excede alcada de {limite_alcada:.2f}.",
        })

    return anomalias_item


def _detectar_anomalias(faturas: list[dict[str, Any]], limite_alcada: float) -> list[dict[str, str]]:
    contagem_numeros = Counter(item["numero"] for item in faturas)
    anomalias: list[dict[str, str]] = []
    for item in faturas:
        anomalias.extend(_avaliar_anomalias_item(item, contagem_numeros, limite_alcada))
    return sorted(anomalias, key=lambda registro: (registro["arquivo"], registro["tipo"]))


def _gerar_resumo_fornecedor(faturas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    acumulado: dict[str, dict[str, Any]] = {}
    for item in faturas:
        razao = item["razao_social"]
        if razao not in acumulado:
            acumulado[razao] = {"razao_social": razao, "qtd_faturas": 0, "total_brl": 0.0}
        acumulado[razao]["qtd_faturas"] += 1
        acumulado[razao]["total_brl"] = round(acumulado[razao]["total_brl"] + item["valor_brl"], 2)

    return sorted(acumulado.values(), key=lambda registro: registro["total_brl"], reverse=True)


def _salvar_excel_faturas(
    caminho_excel: Path,
    faturas: list[dict[str, Any]],
    pendencias: list[dict[str, str]],
    resumo: list[dict[str, Any]],
    anomalias: list[dict[str, str]],
    logger: logging.Logger,
) -> None:
    caminho_excel.parent.mkdir(parents=True, exist_ok=True)

    colunas_faturas = [
        "arquivo", "numero", "documento", "razao_social", "categoria",
        "emissao", "vencimento", "moeda", "valor_original", "cotacao", "valor_brl", "email_contato",
    ]
    dataframe_faturas = pd.DataFrame(faturas, columns=colunas_faturas)
    dataframe_pendencias = pd.DataFrame(pendencias, columns=["arquivo", "motivo"])
    dataframe_resumo = pd.DataFrame(resumo, columns=["razao_social", "qtd_faturas", "total_brl"])
    dataframe_anomalias = pd.DataFrame(anomalias, columns=["arquivo", "tipo", "detalhe"])

    with pd.ExcelWriter(caminho_excel, engine="openpyxl") as writer:
        dataframe_faturas.to_excel(writer, sheet_name="faturas", index=False)
        dataframe_pendencias.to_excel(writer, sheet_name="pendencias", index=False)
        dataframe_resumo.to_excel(writer, sheet_name="resumo_fornecedor", index=False)
        dataframe_anomalias.to_excel(writer, sheet_name="anomalias", index=False)

    logger.info(
        f"Relatório Excel salvo em {caminho_excel} | "
        f"Faturas: {len(faturas)}, Pendências: {len(pendencias)}, Anomalias: {len(anomalias)}."
    )


def _verificar_campo_ausente(dados: dict[str, Any]) -> str | None:
    for campo in CAMPOS_OBRIGATORIOS:
        if dados.get(campo) is None:
            return campo
    return None


def _processar_um_pdf(
    caminho_pdf: Path,
    cadastro: dict[str, dict[str, str]],
    cotacoes: dict[str, float],
    logger: logging.Logger,
) -> tuple[dict[str, Any] | None, dict[str, str] | None]:
    nome_arquivo = caminho_pdf.name
    texto = _extrair_texto_pdf(caminho_pdf)
    if texto is None:
        logger.warning(f"[{nome_arquivo}] Pendência: ARQUIVO_ILEGIVEL")
        return None, {"arquivo": nome_arquivo, "motivo": "ARQUIVO_ILEGIVEL"}

    dados = _extrair_campos_regex(texto)
    campo_faltante = _verificar_campo_ausente(dados)
    if campo_faltante is not None:
        logger.warning(f"[{nome_arquivo}] Pendência: CAMPO_AUSENTE:{campo_faltante}")
        return None, {"arquivo": nome_arquivo, "motivo": f"CAMPO_AUSENTE:{campo_faltante}"}

    fornecedor = cadastro.get(dados["documento"])
    if fornecedor is None:
        logger.warning(f"[{nome_arquivo}] Pendência: FORNECEDOR_NAO_CADASTRADO ({dados['documento']})")
        return None, {"arquivo": nome_arquivo, "motivo": "FORNECEDOR_NAO_CADASTRADO"}

    moeda = fornecedor["moeda"]
    cotacao = cotacoes.get(moeda, 1.0)
    valor_original = float(dados["valor_original"])
    valor_brl = round(valor_original * cotacao, 2)
    email_mascarado = mascarar_email(dados["email_contato"])

    logger.info(
        f"[{nome_arquivo}] Fatura {dados['numero']} processada ({moeda} {valor_original:.2f} -> BRL {valor_brl:.2f}) | "
        f"Contato: {email_mascarado}"
    )

    registro_fatura = {
        "arquivo": nome_arquivo,
        "numero": dados["numero"],
        "documento": dados["documento"],
        "razao_social": fornecedor["razao_social"],
        "categoria": fornecedor["categoria"],
        "emissao": dados["emissao"],
        "vencimento": dados["vencimento"],
        "moeda": moeda,
        "valor_original": valor_original,
        "cotacao": cotacao,
        "valor_brl": valor_brl,
        "email_contato": dados["email_contato"],
    }
    return registro_fatura, None


def processar_faturas(configuracao: Config, logger: logging.Logger) -> None:
    pasta_faturas = configuracao.DADOS_DIR / "faturas"
    arquivos_pdf = sorted(pasta_faturas.glob("*.pdf"))

    cadastro = _carregar_cadastro_fornecedores(configuracao.DADOS_DIR / "fornecedores.xlsx", logger)
    cotacoes = asyncio.run(_obter_cotacoes_paralelo(configuracao, logger))

    faturas_validas: list[dict[str, Any]] = []
    pendencias: list[dict[str, str]] = []

    for pdf in arquivos_pdf:
        fatura, pendencia = _processar_um_pdf(pdf, cadastro, cotacoes, logger)
        if pendencia is not None:
            pendencias.append(pendencia)
            continue
        if fatura is not None:
            faturas_validas.append(fatura)

    faturas_ordenadas = sorted(faturas_validas, key=lambda item: item["numero"])
    pendencias_ordenadas = sorted(pendencias, key=lambda item: item["arquivo"])
    resumo = _gerar_resumo_fornecedor(faturas_ordenadas)
    anomalias = _detectar_anomalias(faturas_ordenadas, configuracao.LIMITE_ALCADA)

    caminho_saida = configuracao.SAIDA_DIR / "relatorio_faturas.xlsx"
    _salvar_excel_faturas(caminho_saida, faturas_ordenadas, pendencias_ordenadas, resumo, anomalias, logger)
