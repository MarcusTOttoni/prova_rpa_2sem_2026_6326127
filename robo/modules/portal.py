import csv
import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from selenium import webdriver
from selenium.common.exceptions import NoSuchElementException, TimeoutException, WebDriverException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait

from config.settings import Config
from modules.estado import carregar_estado, registrar_portal_aprovado
from modules.lotes import normalizar_valor

MAPA_CENTRO_CUSTO = {
    "tecnologia": "CC-100",
    "limpeza": "CC-200",
    "logistica": "CC-300",
    "escritorio": "CC-400",
    "marketing": "CC-500",
}


def _iniciar_driver() -> WebDriver:
    opcoes = Options()
    # opcoes.add_argument("--headless=new")
    opcoes.add_argument("--disable-gpu")
    opcoes.add_argument("--no-sandbox")
    opcoes.add_argument("--disable-dev-shm-usage")
    opcoes.add_argument("--window-size=1366,768")
    return webdriver.Chrome(options=opcoes)



def _fazer_login(driver: WebDriver, wait: WebDriverWait, configuracao: Config, logger: logging.Logger) -> None:
    driver.get(configuracao.PORTAL_URL)

    campo_usuario = wait.until(
        EC.visibility_of_element_located((By.CSS_SELECTOR, "input[name='usuario'], input#usuario, input[type='text']"))
    )
    campo_senha = driver.find_element(By.CSS_SELECTOR, "input[name='senha'], input#senha, input[type='password']")
    botao_entrar = driver.find_element(By.XPATH, "//button[@type='submit'] | //input[@type='submit']")

    campo_usuario.clear()
    campo_usuario.send_keys(configuracao.PORTAL_USER)
    campo_senha.clear()
    campo_senha.send_keys(configuracao.PORTAL_PASS)
    botao_entrar.click()

    wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "#conteudo")))
    logger.info("Login realizado com sucesso no Portal de Fornecedores.")


def _extrair_uma_linha_tabela(linha_el: Any) -> dict[str, str]:
    numero = linha_el.find_element(By.CSS_SELECTOR, "td.numero").text.strip()
    fornecedor = linha_el.find_element(By.CSS_SELECTOR, "td.fornecedor").text.strip()
    cnpj = linha_el.find_element(By.CSS_SELECTOR, "td.cnpj").text.strip()
    categoria = linha_el.find_element(By.CSS_SELECTOR, "td.categoria").text.strip()
    valor_num = normalizar_valor(linha_el.find_element(By.CSS_SELECTOR, "td.valor").text)
    valor_formatado = f"{valor_num:.2f}" if valor_num is not None else "0.00"
    vencimento = linha_el.find_element(By.CSS_SELECTOR, "td.vencimento").text.strip()
    link_aprovar = linha_el.find_element(By.CSS_SELECTOR, "a.aprovar").get_attribute("href") or ""

    return {
        "numero": numero,
        "fornecedor": fornecedor,
        "cnpj": cnpj,
        "categoria": categoria,
        "valor": valor_formatado,
        "vencimento": vencimento,
        "_url_aprovar": link_aprovar,
    }


def _extrair_linhas_pagina_atual(driver: WebDriver, wait: WebDriverWait) -> list[dict[str, str]]:
    wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "#conteudo")))
    linhas_elementos = driver.find_elements(By.CSS_SELECTOR, "#tabela-faturas tbody tr")
    return [_extrair_uma_linha_tabela(linha_el) for linha_el in linhas_elementos]


def _avancar_proxima_pagina(driver: WebDriver, wait: WebDriverWait) -> bool:
    try:
        botao_proxima = driver.find_element(By.CSS_SELECTOR, "button#proxima")
    except NoSuchElementException:
        return False

    if not botao_proxima.is_enabled() or botao_proxima.get_attribute("disabled") is not None:
        return False

    botao_proxima.click()
    wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "#conteudo")))
    return True


def _extrair_todas_pendencias(driver: WebDriver, wait: WebDriverWait, logger: logging.Logger) -> list[dict[str, str]]:
    todas_pendencias: list[dict[str, str]] = []
    pagina = 1

    while True:
        logger.info(f"Extraindo pendências da página {pagina} do portal...")
        todas_pendencias.extend(_extrair_linhas_pagina_atual(driver, wait))
        if not _avancar_proxima_pagina(driver, wait):
            break
        pagina += 1

    logger.info(f"Total de pendências extraídas do portal: {len(todas_pendencias)}.")
    return todas_pendencias
def _obter_centro_custo(categoria: str) -> str:
    chave = categoria.strip().lower()
    chave = (
        chave.replace("ó", "o")
        .replace("í", "i")
        .replace("á", "a")
        .replace("é", "e")
        .replace("ú", "u")
    )
    return MAPA_CENTRO_CUSTO.get(chave, "CC-100")


def _ler_protocolo_comprovante(driver: WebDriver, wait: WebDriverWait, aba_original: str) -> str:
    link_comprovante = wait.until(
        EC.element_to_be_clickable(
            (By.XPATH, "//a[contains(normalize-space(.), 'Comprovante') or contains(@href, 'comprovante')]")
        )
    )
    link_comprovante.click()

    wait.until(EC.number_of_windows_to_be(2))
    nova_aba = [aba for aba in driver.window_handles if aba != aba_original][0]
    driver.switch_to.window(nova_aba)

    corpo_texto = wait.until(EC.presence_of_element_located((By.TAG_NAME, "body"))).text
    match_proto = re.search(r"(?:Protocolo|PROT)\s*:?\s*([A-Z0-9-]+)", corpo_texto, flags=re.IGNORECASE)
    protocolo = match_proto.group(1) if match_proto else corpo_texto.strip().splitlines()[-1].strip()

    driver.close()
    driver.switch_to.window(aba_original)
    return protocolo


def _aprovar_fatura_no_portal(
    driver: WebDriver,
    wait: WebDriverWait,
    fatura: dict[str, str],
    configuracao: Config,
) -> tuple[str, str]:
    url_destino = fatura["_url_aprovar"] or urljoin(
        configuracao.PORTAL_URL, f"aprovar.html?numero={fatura['numero']}"
    )
    driver.get(url_destino)

    select_el = wait.until(
        EC.visibility_of_element_located((By.CSS_SELECTOR, "select#centro_custo, select[name='centro_custo'], select"))
    )
    centro_custo = _obter_centro_custo(fatura["categoria"])
    Select(select_el).select_by_value(centro_custo)

    iframe_obs = wait.until(EC.presence_of_element_located((By.TAG_NAME, "iframe")))
    driver.switch_to.frame(iframe_obs)
    campo_obs = wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "textarea, input[type='text'], body")))
    campo_obs.clear()
    campo_obs.send_keys(f"Aprovado pelo robo - RA {configuracao.SEU_RA}")
    driver.switch_to.default_content()

    aba_original = driver.current_window_handle
    botao_aprovar = wait.until(
        EC.element_to_be_clickable((By.XPATH, "//button[contains(normalize-space(.), 'Aprovar fatura')]"))
    )
    botao_aprovar.click()

    alerta = wait.until(EC.alert_is_present())
    alerta.accept()

    protocolo = _ler_protocolo_comprovante(driver, wait, aba_original)
    return centro_custo, protocolo


def _processar_uma_aprovacao(
    driver: WebDriver,
    wait: WebDriverWait,
    fatura: dict[str, str],
    estado: dict[str, Any],
    configuracao: Config,
    logger: logging.Logger,
) -> dict[str, str]:
    numero = fatura["numero"]
    historico_portal = estado.get("portal_aprovados", {})

    if numero in historico_portal:
        previo = historico_portal[numero]
        logger.info(f"[{numero}] Fatura já aprovada anteriormente (estado local). Reaproveitando protocolo.")
        return {
            "numero": numero,
            "centro_custo": previo.get("centro_custo", ""),
            "status": previo.get("status", "APROVADA"),
            "protocolo": previo.get("protocolo", ""),
        }

    valor = float(fatura["valor"])
    if valor > configuracao.LIMITE_ALCADA:
        logger.warning(f"[{numero}] Valor {valor:.2f} excede alçada ({configuracao.LIMITE_ALCADA:.2f}) -> AGUARDANDO_HUMANO.")
        return {
            "numero": numero,
            "centro_custo": "",
            "status": "AGUARDANDO_HUMANO",
            "protocolo": "",
        }

    centro_custo, protocolo = _aprovar_fatura_no_portal(driver, wait, fatura, configuracao)
    registrar_portal_aprovado(estado, numero, centro_custo, "APROVADA", protocolo)
    logger.info(f"[{numero}] Aprovada no portal | CC: {centro_custo} | Protocolo: {protocolo}")

    return {
        "numero": numero,
        "centro_custo": centro_custo,
        "status": "APROVADA",
        "protocolo": protocolo,
    }


def _salvar_csv(registros: list[dict[str, str]], colunas: list[str], caminho_saida: Path, logger: logging.Logger) -> None:
    caminho_saida.parent.mkdir(parents=True, exist_ok=True)
    with open(caminho_saida, mode="w", encoding="utf-8", newline="") as arquivo:
        escritor = csv.DictWriter(arquivo, fieldnames=colunas, extrasaction="ignore")
        escritor.writeheader()
        escritor.writerows(registros)
    logger.info(f"Arquivo salvo: {caminho_saida} ({len(registros)} linhas).")


def executar_portal(configuracao: Config, logger: logging.Logger) -> None:
    driver = _iniciar_driver()
    wait = WebDriverWait(driver, configuracao.TIMEOUT_SEGUNDOS)
    estado = carregar_estado()

    try:
        _fazer_login(driver, wait, configuracao, logger)
        pendencias = _extrair_todas_pendencias(driver, wait, logger)

        colunas_pendencias = ["numero", "fornecedor", "cnpj", "categoria", "valor", "vencimento"]
        _salvar_csv(pendencias, colunas_pendencias, configuracao.SAIDA_DIR / "portal_pendencias.csv", logger)

        aprovacoes: list[dict[str, str]] = []
        for fatura in pendencias:
            try:
                resultado = _processar_uma_aprovacao(driver, wait, fatura, estado, configuracao, logger)
                aprovacoes.append(resultado)
            except (TimeoutException, WebDriverException, ValueError) as erro:
                logger.error(f"[{fatura['numero']}] Falha ao processar aprovação no portal: {erro}")

        colunas_aprovacoes = ["numero", "centro_custo", "status", "protocolo"]
        _salvar_csv(aprovacoes, colunas_aprovacoes, configuracao.SAIDA_DIR / "portal_aprovacoes.csv", logger)
    finally:
        driver.quit()
        logger.info("Navegador Selenium encerrado.")
