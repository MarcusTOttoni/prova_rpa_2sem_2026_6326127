import logging
import re
from logging.handlers import RotatingFileHandler
from config.settings import SAIDA_DIR


def mascarar_email(texto: str) -> str:
    return re.sub(
        r"([a-zA-Z0-9_.+-]{1,2})[a-zA-Z0-9_.+-]*(@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)",
        r"\1***\2",
        texto,
    )


class FiltroLgpd(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        mensagem_formatada = record.getMessage()
        record.msg = mascarar_email(mensagem_formatada)
        record.args = ()
        return True


def configurar_logger(nome: str = "ContaFacilBot") -> logging.Logger:
    logger = logging.getLogger(nome)
    if logger.handlers:
        return logger

    log_dir = SAIDA_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "robo.log"

    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addFilter(FiltroLgpd())

    formato = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(threadName)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        log_file, maxBytes=1_048_576, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formato)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formato)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    return logger
