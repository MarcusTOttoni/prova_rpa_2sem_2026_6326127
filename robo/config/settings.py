import os
from dataclasses import dataclass, fields
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
DADOS_DIR = BASE_DIR.parent / "dados"
SAIDA_DIR = BASE_DIR / "saida"
ESTADO_DIR = BASE_DIR / "estado"

load_dotenv(BASE_DIR / ".env")


def _parse_bool(valor: str | None, padrao: bool = False) -> bool:
    if valor is None or valor.strip() == "":
        return padrao
    texto = valor.strip().lower()
    if texto in ("true", "1", "sim", "yes", "on"):
        return True
    if texto in ("false", "0", "nao", "não", "no", "off"):
        return False
    raise ValueError(f"Valor booleano inválido no .env: {valor!r}")


def _parse_int(valor: str | None, padrao: int) -> int:
    if valor is None or valor.strip() == "":
        return padrao
    try:
        return int(valor.strip())
    except ValueError as erro:
        raise ValueError(f"Valor inteiro inválido no .env: {valor!r}") from erro


def _parse_float(valor: str | None, padrao: float) -> float:
    if valor is None or valor.strip() == "":
        return padrao
    try:
        return float(valor.strip())
    except ValueError as erro:
        raise ValueError(f"Valor decimal inválido no .env: {valor!r}") from erro


@dataclass(frozen=True)
class Config:
    BOT_NAME: str
    SEU_RA: str
    MAX_RETRIES: int
    TIMEOUT_SEGUNDOS: float
    MODO_PRODUCAO: bool
    LIMITE_ALCADA: float
    LIMITE_MARKETING: float
    DADOS_DIR: Path
    SAIDA_DIR: Path
    ESTADO_DIR: Path
    PORTAL_URL: str
    PORTAL_USER: str
    PORTAL_PASS: str
    CATALOGO_URL: str
    API_COTACAO_URL: str
    API_ERP_URL: str
    API_ERP_TOKEN: str
    SMTP_HOST: str
    SMTP_PORT: int
    SMTP_USE_TLS: bool
    SMTP_USER: str
    SMTP_PASS: str
    EMAIL_REMETENTE: str
    EMAIL_DESTINATARIO: str


def carregar_config() -> Config:
    return Config(
        BOT_NAME=os.getenv("BOT_NAME", "").strip() or "ContaFacilBot",
        SEU_RA=os.getenv("SEU_RA", "").strip() or "000000",
        MAX_RETRIES=_parse_int(os.getenv("MAX_RETRIES"), 3),
        TIMEOUT_SEGUNDOS=_parse_float(os.getenv("TIMEOUT_SEGUNDOS"), 10.0),
        MODO_PRODUCAO=_parse_bool(os.getenv("MODO_PRODUCAO"), False),
        LIMITE_ALCADA=_parse_float(os.getenv("LIMITE_ALCADA"), 10000.00),
        LIMITE_MARKETING=_parse_float(os.getenv("LIMITE_MARKETING"), 5000.00),
        DADOS_DIR=DADOS_DIR,
        SAIDA_DIR=SAIDA_DIR,
        ESTADO_DIR=ESTADO_DIR,
        PORTAL_URL=os.getenv("PORTAL_URL", "").strip() or "http://localhost:8000/portal/login.html",
        PORTAL_USER=os.getenv("PORTAL_USER", "").strip(),
        PORTAL_PASS=os.getenv("PORTAL_PASS", "").strip(),
        CATALOGO_URL=os.getenv("CATALOGO_URL", "").strip() or "http://localhost:8000/catalogo/",
        API_COTACAO_URL=os.getenv("API_COTACAO_URL", "").strip() or "http://localhost:8000/api/cotacao",
        API_ERP_URL=os.getenv("API_ERP_URL", "").strip() or "http://localhost:8000/api/erp/lancamentos",
        API_ERP_TOKEN=os.getenv("API_ERP_TOKEN", "").strip(),
        SMTP_HOST=os.getenv("SMTP_HOST", "").strip() or "localhost",
        SMTP_PORT=_parse_int(os.getenv("SMTP_PORT"), 1025),
        SMTP_USE_TLS=_parse_bool(os.getenv("SMTP_USE_TLS"), False),
        SMTP_USER=os.getenv("SMTP_USER", "").strip(),
        SMTP_PASS=os.getenv("SMTP_PASS", "").strip(),
        EMAIL_REMETENTE=os.getenv("EMAIL_REMETENTE", "").strip() or "robo@contafacil.com",
        EMAIL_DESTINATARIO=os.getenv("EMAIL_DESTINATARIO", "").strip() or "gestor@contafacil.com",
    )


def exibir_config(configuracao: Config) -> None:
    segredos = {"PORTAL_PASS", "API_ERP_TOKEN", "SMTP_PASS"}
    print("=== CONFIGURAÇÕES CARREGADAS ===")
    for campo in fields(configuracao):
        valor = getattr(configuracao, campo.name)
        tipo = type(valor).__name__
        valor_exibido = "****" if campo.name in segredos else repr(valor)
        print(f"{campo.name} ({tipo}): {valor_exibido}")


