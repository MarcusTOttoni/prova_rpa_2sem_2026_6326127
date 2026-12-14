import csv
import logging
import queue
import threading
from pathlib import Path
from typing import Any

import pandas as pd
import requests
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential

from config.settings import Config
from modules.estado import carregar_estado, registrar_erp_lancado

TOTAL_WORKERS = 3


class ErroTransitorioErp(Exception):
    """Exceção interna para disparar retry apenas em HTTP 503 ou falha de conexão."""


def _carregar_faturas_excel(caminho_excel: Path) -> list[dict[str, Any]]:
    if not caminho_excel.exists():
        raise FileNotFoundError(
            f"Relatório de faturas não encontrado: {caminho_excel}. Execute 'faturas' antes de 'erp'."
        )

    dataframe = pd.read_excel(
        caminho_excel,
        sheet_name="faturas",
        dtype={"numero": str, "documento": str, "vencimento": str},
    )
    registros: list[dict[str, Any]] = []
    for _, linha in dataframe.iterrows():
        registros.append({
            "numero": str(linha["numero"]).strip(),
            "documento": str(linha["documento"]).strip(),
            "vencimento": str(linha["vencimento"]).strip(),
            "valor_brl": round(float(linha["valor_brl"]), 2),
        })
    return registros


def _enviar_requisicao_unica(
    payload: dict[str, Any],
    url_erp: str,
    token: str,
    timeout: float,
    logger: logging.Logger,
) -> tuple[str, str]:
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    try:
        resposta = requests.post(url_erp, json=payload, headers=headers, timeout=timeout)
    except requests.RequestException as erro:
        raise ErroTransitorioErp(f"Erro de conexão com o ERP: {erro}") from erro

    if resposta.status_code == 503:
        raise ErroTransitorioErp("API do ERP temporariamente indisponível (HTTP 503).")

    if resposta.status_code == 201:
        dados = resposta.json() if resposta.content else {}
        id_erp = str(dados.get("id_erp") or dados.get("id") or "")
        return "LANCADO", id_erp

    if resposta.status_code == 409:
        dados = resposta.json() if resposta.content else {}
        id_erp = str(dados.get("id_erp") or dados.get("id") or "")
        return "JA_LANCADO", id_erp

    logger.error(f"[{payload['numero']}] Erro definitivo na API do ERP: HTTP {resposta.status_code}.")
    return "FALHA", ""


def _enviar_com_retry(
    fatura: dict[str, Any],
    configuracao: Config,
    logger: logging.Logger,
) -> dict[str, Any]:
    numero = fatura["numero"]
    tentativas_feitas = 0
    estrategia_retry = Retrying(
        stop=stop_after_attempt(max(1, configuracao.MAX_RETRIES)),
        wait=wait_exponential(multiplier=0.5, min=0.5, max=4.0),
        retry=retry_if_exception_type(ErroTransitorioErp),
        reraise=True,
    )

    try:
        for tentativa in estrategia_retry:
            with tentativa:
                tentativas_feitas = tentativa.retry_state.attempt_number
                status, id_erp = _enviar_requisicao_unica(
                    fatura,
                    configuracao.API_ERP_URL,
                    configuracao.API_ERP_TOKEN,
                    configuracao.TIMEOUT_SEGUNDOS,
                    logger,
                )
                return {
                    "numero": numero,
                    "status": status,
                    "id_erp": id_erp,
                    "tentativas": tentativas_feitas,
                }
    except ErroTransitorioErp as erro:
        logger.error(f"[{numero}] Falha após {tentativas_feitas} tentativa(s): {erro}")

    return {
        "numero": numero,
        "status": "FALHA",
        "id_erp": "",
        "tentativas": tentativas_feitas,
    }


def _worker_erp(
    fila: queue.Queue[dict[str, Any] | None],
    resultados: list[dict[str, Any]],
    trava_resultados: threading.Lock,
    estado: dict[str, Any],
    configuracao: Config,
    logger: logging.Logger,
) -> None:
    while True:
        item = fila.get()
        if item is None:
            fila.task_done()
            break

        try:
            resultado = _enviar_com_retry(item, configuracao, logger)
            with trava_resultados:
                resultados.append(resultado)

            if resultado["status"] in ("LANCADO", "JA_LANCADO"):
                registrar_erp_lancado(
                    estado,
                    resultado["numero"],
                    resultado["status"],
                    resultado["id_erp"],
                    resultado["tentativas"],
                )
            logger.info(
                f"[{resultado['numero']}] Status ERP: {resultado['status']} | "
                f"ID: {resultado['id_erp'] or '-'} | Tentativas: {resultado['tentativas']}"
            )
        finally:
            fila.task_done()


def _enfileirar_pendentes(
    faturas: list[dict[str, Any]],
    historico_erp: dict[str, Any],
    fila: queue.Queue[dict[str, Any] | None],
    logger: logging.Logger,
) -> list[dict[str, Any]]:
    ja_concluidos: list[dict[str, Any]] = []
    for fatura in faturas:
        numero = fatura["numero"]
        registro_previo = historico_erp.get(numero)
        if registro_previo and registro_previo.get("status") in ("LANCADO", "JA_LANCADO"):
            logger.info(f"[{numero}] Já lançado anteriormente (estado local). Ignorando POST.")
            ja_concluidos.append({
                "numero": numero,
                "status": "JA_LANCADO",
                "id_erp": registro_previo.get("id_erp", ""),
                "tentativas": 0,
            })
            continue
        fila.put(fatura)
    return ja_concluidos


def _salvar_lancamentos_csv(resultados: list[dict[str, Any]], caminho_saida: Path, logger: logging.Logger) -> None:
    caminho_saida.parent.mkdir(parents=True, exist_ok=True)
    colunas = ["numero", "status", "id_erp", "tentativas"]
    with open(caminho_saida, mode="w", encoding="utf-8", newline="") as arquivo:
        escritor = csv.DictWriter(arquivo, fieldnames=colunas)
        escritor.writeheader()
        escritor.writerows(resultados)
    logger.info(f"Lançamentos do ERP salvos em {caminho_saida} ({len(resultados)} registros).")


def lancar_faturas_erp(configuracao: Config, logger: logging.Logger) -> list[dict[str, Any]]:
    caminho_excel = configuracao.SAIDA_DIR / "relatorio_faturas.xlsx"
    faturas = _carregar_faturas_excel(caminho_excel)

    estado = carregar_estado()
    fila: queue.Queue[dict[str, Any] | None] = queue.Queue()
    resultados = _enfileirar_pendentes(faturas, estado.get("erp_lancados", {}), fila, logger)
    trava_resultados = threading.Lock()

    workers: list[threading.Thread] = []
    for indice in range(TOTAL_WORKERS):
        thread = threading.Thread(
            target=_worker_erp,
            name=f"WorkerERP-{indice + 1}",
            args=(fila, resultados, trava_resultados, estado, configuracao, logger),
        )
        thread.start()
        workers.append(thread)

    for _ in range(TOTAL_WORKERS):
        fila.put(None)

    fila.join()
    for thread in workers:
        thread.join()

    ordem_original = {fatura["numero"]: idx for idx, fatura in enumerate(faturas)}
    resultados_ordenados = sorted(resultados, key=lambda item: ordem_original.get(item["numero"], 0))

    _salvar_lancamentos_csv(resultados_ordenados, configuracao.SAIDA_DIR / "lancamentos_erp.csv", logger)
    return resultados_ordenados
