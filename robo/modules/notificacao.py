import csv
import logging
import smtplib
from collections import Counter
from email.message import EmailMessage
from pathlib import Path

import pandas as pd
from config.settings import Config
from modules.logger import mascarar_email

def _contar_status_csv(caminho_csv: Path, coluna_status: str) -> Counter[str]:
    if not caminho_csv.exists():
        return Counter()
    with open(caminho_csv, mode="r", encoding="utf-8") as arquivo:
        leitor = csv.DictReader(arquivo)
        return Counter((linha.get(coluna_status) or "").strip() for linha in leitor)

def _contar_linhas_csv(caminho_csv: Path) -> int:
    if not caminho_csv.exists():
        return 0
    with open(caminho_csv, mode="r", encoding="utf-8") as arquivo:
        return sum(1 for _ in csv.DictReader(arquivo))

def _contar_abas_excel(caminho_excel: Path) -> dict[str, int]:
    if not caminho_excel.exists():
        return {"faturas": 0, "pendencias": 0, "faturas_com_anomalia": 0, "total_anomalias": 0}

    abas = pd.read_excel(caminho_excel, sheet_name=["faturas", "pendencias", "anomalias"])
    df_anomalias = abas["anomalias"]
    faturas_unicas_anomalia = int(df_anomalias["arquivo"].nunique()) if not df_anomalias.empty else 0

    return {
        "faturas": len(abas["faturas"]),
        "pendencias": len(abas["pendencias"]),
        "faturas_com_anomalia": faturas_unicas_anomalia,
        "total_anomalias": len(df_anomalias),
    }

def _formatar_contadores(contagem: Counter[str]) -> str:
    if not contagem:
        return "  - Nenhum registro encontrado"
    return "\n".join(f"  - {status}: {qtd}" for status, qtd in sorted(contagem.items()))

def _montar_corpo_resumo(saida_dir: Path) -> str:
    status_lotes = _contar_status_csv(saida_dir / "lote_resultado.csv", "status")
    status_erp = _contar_status_csv(saida_dir / "lancamentos_erp.csv", "status")
    status_portal = _contar_status_csv(saida_dir / "portal_aprovacoes.csv", "status")
    total_catalogo = _contar_linhas_csv(saida_dir / "catalogo.csv")
    totais_excel = _contar_abas_excel(saida_dir / "relatorio_faturas.xlsx")

    lancadas_erp = status_erp.get("LANCADO", 0) + status_erp.get("JA_LANCADO", 0)
    falhas_erp = status_erp.get("FALHA", 0)

    return (
        "Olá,\n\n"
        "Segue o resumo consolidado da execução do robô ContaFacil RPA:\n\n"
        "1. Pagamentos em Lote (por status):\n"
        f"{_formatar_contadores(status_lotes)}\n\n"
        "2. Faturas PDF e Lançamentos ERP:\n"
        f"  - Faturas válidas lidas: {totais_excel['faturas']}\n"
        f"  - Faturas lançadas/confirmadas no ERP: {lancadas_erp} (Falhas: {falhas_erp})\n"
        f"  - Faturas pendentes (PDF): {totais_excel['pendencias']}\n"
        f"  - Faturas com anomalias: {totais_excel['faturas_com_anomalia']} "
        f"(total de ocorrências: {totais_excel['total_anomalias']})\n\n"
        "3. Aprovações no Portal de Fornecedores:\n"
        f"{_formatar_contadores(status_portal)}\n\n"
        "4. Catálogo de Preços:\n"
        f"  - Produtos extraídos: {total_catalogo}\n\n"
        "Em anexo segue o relatório completo (relatorio_faturas.xlsx).\n\n"
        "Atenciosamente,\n"
        "Robô ContaFacil BPO"
    )

def _anexar_excel(mensagem: EmailMessage, caminho_excel: Path, logger: logging.Logger) -> None:
    if not caminho_excel.exists():
        logger.warning(f"Anexo não encontrado para envio de e-mail: {caminho_excel}")
        return

    conteudo = caminho_excel.read_bytes()
    mensagem.add_attachment(
        conteudo,
        maintype="application",
        subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=caminho_excel.name,
    )

def _despachar_smtp(mensagem: EmailMessage, configuracao: Config, logger: logging.Logger) -> None:
    try:
        with smtplib.SMTP(
            configuracao.SMTP_HOST,
            configuracao.SMTP_PORT,
            timeout=configuracao.TIMEOUT_SEGUNDOS,
        ) as smtp:
            if configuracao.SMTP_USE_TLS:
                smtp.starttls()
            if configuracao.SMTP_USER and configuracao.SMTP_PASS:
                smtp.login(configuracao.SMTP_USER, configuracao.SMTP_PASS)
            smtp.send_message(mensagem)
    except (smtplib.SMTPException, OSError) as erro:
        logger.error(
            f"Falha ao enviar e-mail via SMTP ({configuracao.SMTP_HOST}:{configuracao.SMTP_PORT}): {erro}"
        )
        raise

def enviar_resumo_email(configuracao: Config, logger: logging.Logger) -> None:
    mensagem = EmailMessage()
    mensagem["From"] = configuracao.EMAIL_REMETENTE
    mensagem["To"] = configuracao.EMAIL_DESTINATARIO
    mensagem["Subject"] = f"[RPA ContaFacil] Resumo da execucao - {configuracao.BOT_NAME}"

    corpo = _montar_corpo_resumo(configuracao.SAIDA_DIR)
    mensagem.set_content(corpo)

    caminho_excel = configuracao.SAIDA_DIR / "relatorio_faturas.xlsx"
    _anexar_excel(mensagem, caminho_excel, logger)

    _despachar_smtp(mensagem, configuracao, logger)
    destinatario_log = mascarar_email(configuracao.EMAIL_DESTINATARIO)
    logger.info(f"E-mail de resumo enviado com sucesso para {destinatario_log}.")
