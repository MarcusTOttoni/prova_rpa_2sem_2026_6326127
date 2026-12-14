import csv
import logging
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup, Tag
from config.settings import Config


def _construir_user_agent(configuracao: Config) -> str:
    return f"{configuracao.BOT_NAME}/1.0 (RA {configuracao.SEU_RA})"


def _carregar_robots(url_base: str, user_agent: str, logger: logging.Logger) -> tuple[RobotFileParser, float]:
    parsed = urlparse(url_base)
    url_robots = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    parser = RobotFileParser()
    parser.set_url(url_robots)

    try:
        parser.read()
        atraso = parser.crawl_delay(user_agent)
        crawl_delay = float(atraso) if atraso is not None else 0.0
        logger.info(f"robots.txt carregado ({url_robots}) | Crawl-delay: {crawl_delay}s.")
        return parser, crawl_delay
    except Exception as erro:
        logger.warning(f"Falha ao ler {url_robots}: {erro}. Seguindo sem atraso.")
        return parser, 0.0


def _limpar_texto(texto: str | None) -> str:
    if not texto:
        return ""
    return " ".join(texto.split())


def _extrair_preco_numerico(texto_preco: str) -> str:
    limpo = texto_preco.replace("R$", "").strip()
    if "," in limpo:
        limpo = limpo.replace(".", "").replace(",", ".")
    match = re.search(r"\d+(?:\.\d+)?", limpo)
    if not match:
        return "0.00"
    return f"{float(match.group()):.2f}"


def _escolher_preco_e_promocao(card: Tag) -> tuple[str, str]:
    el_promo = card.select_one(".preco--promocional")
    if el_promo:
        return _extrair_preco_numerico(_limpar_texto(el_promo.get_text())), "sim"

    el_regular = card.select_one(".preco--regular")
    texto_regular = _limpar_texto(el_regular.get_text()) if el_regular else ""
    return _extrair_preco_numerico(texto_regular), "nao"


def _extrair_dados_card(card: Tag) -> dict[str, str] | None:
    el_sku = card.select_one(".sku")
    el_nome = card.select_one(".produto-nome")
    el_fornecedor = card.select_one(".fornecedor")

    sku_attr = _limpar_texto(str(card.get("data-sku") or ""))
    sku = sku_attr or (_limpar_texto(el_sku.get_text()) if el_sku else "")
    nome = _limpar_texto(el_nome.get_text()) if el_nome else ""

    if not sku or not nome:
        return None

    fornecedor = _limpar_texto(el_fornecedor.get_text()) if el_fornecedor else ""
    preco_final, em_promocao = _escolher_preco_e_promocao(card)

    return {
        "sku": sku,
        "nome": nome,
        "fornecedor": fornecedor,
        "preco": preco_final,
        "em_promocao": em_promocao,
    }


def _encontrar_proxima_pagina(soup: BeautifulSoup, url_atual: str) -> str | None:
    link = soup.select_one("a.proxima[href]")
    if link is None:
        return None
    href = str(link["href"]).strip()
    if not href or href == "#":
        return None
    return urljoin(url_atual, href)


def _baixar_pagina(
    sessao: requests.Session,
    url: str,
    timeout: float,
    logger: logging.Logger,
) -> BeautifulSoup | None:
    try:
        resposta = sessao.get(url, timeout=timeout)
        resposta.raise_for_status()
        return BeautifulSoup(resposta.text, "html.parser")
    except requests.RequestException as erro:
        logger.error(f"Erro na requisição HTTP para {url}: {erro}")
        return None


def _extrair_produtos_da_pagina(soup: BeautifulSoup) -> list[dict[str, str]]:
    itens: list[dict[str, str]] = []
    for card in soup.select("article.produto-card"):
        item = _extrair_dados_card(card)
        if item is not None:
            itens.append(item)
    return itens


def _percorrer_paginas(
    sessao: requests.Session,
    url_inicial: str,
    user_agent: str,
    robots: RobotFileParser,
    crawl_delay: float,
    timeout: float,
    logger: logging.Logger,
) -> list[dict[str, str]]:
    url_atual: str | None = url_inicial
    visitadas: set[str] = set()
    produtos: list[dict[str, str]] = []

    while url_atual and url_atual not in visitadas:
        if not robots.can_fetch(user_agent, url_atual):
            logger.warning(f"URL bloqueada pelo robots.txt: {url_atual}")
            break

        if visitadas and crawl_delay > 0:
            time.sleep(crawl_delay)

        visitadas.add(url_atual)
        logger.info(f"Raspando página do catálogo: {url_atual}")

        soup = _baixar_pagina(sessao, url_atual, timeout, logger)
        if soup is None:
            break

        produtos.extend(_extrair_produtos_da_pagina(soup))
        url_atual = _encontrar_proxima_pagina(soup, url_atual)

    return produtos


def _salvar_catalogo_csv(produtos: list[dict[str, str]], caminho_saida: Path, logger: logging.Logger) -> None:
    caminho_saida.parent.mkdir(parents=True, exist_ok=True)
    colunas = ["sku", "nome", "fornecedor", "preco", "em_promocao"]
    with open(caminho_saida, mode="w", encoding="utf-8", newline="") as arquivo:
        escritor = csv.DictWriter(arquivo, fieldnames=colunas)
        escritor.writeheader()
        escritor.writerows(produtos)
    logger.info(f"Catálogo salvo em {caminho_saida} ({len(produtos)} produtos).")


def raspar_catalogo(configuracao: Config, logger: logging.Logger) -> list[dict[str, str]]:
    user_agent = _construir_user_agent(configuracao)
    robots, crawl_delay = _carregar_robots(configuracao.CATALOGO_URL, user_agent, logger)

    sessao = requests.Session()
    sessao.headers.update({"User-Agent": user_agent})

    try:
        produtos = _percorrer_paginas(
            sessao,
            configuracao.CATALOGO_URL,
            user_agent,
            robots,
            crawl_delay,
            configuracao.TIMEOUT_SEGUNDOS,
            logger,
        )
    finally:
        sessao.close()

    produtos_ordenados = sorted(produtos, key=lambda item: item["sku"])
    _salvar_catalogo_csv(produtos_ordenados, configuracao.SAIDA_DIR / "catalogo.csv", logger)
    return produtos_ordenados
