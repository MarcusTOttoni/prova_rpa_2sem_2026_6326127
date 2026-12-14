import csv
import logging
import time
from pathlib import Path
import pyautogui
import pygetwindow as gw
from config.settings import Config
from modules.estado import carregar_estado, registrar_desktop_lancado

TITULO_JANELA_ERP = "ERP Legado - Contas a Pagar"
TITULO_JANELA_ERRO = "ERP Legado - Erro"

def _configurar_pyautogui() -> None:
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.25

def _formatar_valor_erp(valor_csv: str) -> str:
    return valor_csv.strip().replace(".", ",")

def _carregar_pagamentos_aprovados(caminho_csv: Path, logger: logging.Logger) -> list[dict[str, str]]:
    if not caminho_csv.exists():
        logger.error(f"Arquivo não encontrado: {caminho_csv}. Execute 'lote' antes de 'desktop'.")
        return []

    aprovados: list[dict[str, str]] = []
    with open(caminho_csv, mode="r", encoding="utf-8") as arquivo:
        leitor = csv.DictReader(arquivo)
        for linha in leitor:
            if (linha.get("status") or "").strip() == "APROVADO":
                aprovados.append(linha)
    return aprovados

def _ativar_janela_erp(logger: logging.Logger) -> gw.Window | None:
    janelas = gw.getWindowsWithTitle(TITULO_JANELA_ERP)
    if not janelas:
        logger.error(f"Janela '{TITULO_JANELA_ERP}' não encontrada. Abra o ERP desktop antes de executar.")
        return None

    janela = janelas[0]
    try:
        if janela.isMinimized:
            janela.restore()
        janela.activate()
        time.sleep(0.4)
        # Clica diretamente no primeiro campo (ID do pagamento) da janela 480x300
        pyautogui.click(janela.left + 260, janela.top + 85)
        return janela
    except Exception as erro:
        logger.error(f"Não foi possível focar a janela do ERP: {erro}")
        return None

def _capturar_evidencia(pasta_evidencias: Path, nome_arquivo: str, logger: logging.Logger) -> None:
    pasta_evidencias.mkdir(parents=True, exist_ok=True)
    caminho_imagem = pasta_evidencias / nome_arquivo
    screenshot = pyautogui.screenshot()
    screenshot.save(caminho_imagem)
    logger.info(f"Evidência salva em: {caminho_imagem}")

def _tratar_popup_erro_se_existir(id_pagamento: str, logger: logging.Logger) -> bool:
    janelas_erro = gw.getWindowsWithTitle(TITULO_JANELA_ERRO)
    if not janelas_erro:
        return False

    logger.warning(f"Popup de erro detectado no ERP para o pagamento {id_pagamento}. Fechando com ENTER.")
    pyautogui.press("enter")
    time.sleep(0.2)
    return True

def _preencher_formulario_erp(registro: dict[str, str]) -> None:
    id_pagamento = (registro.get("id_pagamento") or "").strip()
    cnpj = (registro.get("cnpj") or "").strip()
    valor = _formatar_valor_erp(registro.get("valor") or "")
    vencimento = (registro.get("vencimento") or "").strip()

    pyautogui.write(id_pagamento, interval=0.02)
    pyautogui.press("tab")

    pyautogui.write(cnpj, interval=0.02)
    pyautogui.press("tab")

    pyautogui.write(valor, interval=0.02)
    pyautogui.press("tab")

    pyautogui.write(vencimento, interval=0.02)
    pyautogui.press("enter")
    time.sleep(0.25)

def executar_erp_desktop(configuracao: Config, logger: logging.Logger) -> int:
    _configurar_pyautogui()

    caminho_lote = configuracao.SAIDA_DIR / "lote_resultado.csv"
    pagamentos = _carregar_pagamentos_aprovados(caminho_lote, logger)
    if not pagamentos:
        logger.warning("Nenhum pagamento com status APROVADO encontrado para lançamento desktop.")
        return 0

    janela = _ativar_janela_erp(logger)
    if janela is None:
        raise RuntimeError(f"Janela '{TITULO_JANELA_ERP}' não está aberta.")

    estado = carregar_estado()
    ja_lancados = set(estado.get("desktop_lancados", []))
    pasta_evidencias = configuracao.SAIDA_DIR / "evidencias"

    _capturar_evidencia(pasta_evidencias, "01_antes_lancamentos.png", logger)

    lancados_nesta_execucao = 0
    for registro in pagamentos:
        id_pagamento = (registro.get("id_pagamento") or "").strip()
        if id_pagamento in ja_lancados:
            logger.info(f"Pagamento {id_pagamento} já lançado anteriormente (ignorado por idempotência).")
            continue

        _preencher_formulario_erp(registro)
        if _tratar_popup_erro_se_existir(id_pagamento, logger):
            continue

        registrar_desktop_lancado(estado, id_pagamento)
        ja_lancados.add(id_pagamento)
        lancados_nesta_execucao += 1
        logger.info(f"Pagamento {id_pagamento} lançado no ERP Desktop.")

    _capturar_evidencia(pasta_evidencias, "02_depois_lancamentos.png", logger)
    logger.info(f"Etapa desktop concluída. Total de registros lançados nesta execução: {lancados_nesta_execucao}.")
    return lancados_nesta_execucao
