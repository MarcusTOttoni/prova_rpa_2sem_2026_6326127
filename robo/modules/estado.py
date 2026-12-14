import json
import threading
from typing import Any
from config.settings import ESTADO_DIR

ARQUIVO_ESTADO = ESTADO_DIR / "estado.json"
ARQUIVO_TEMPORARIO = ESTADO_DIR / "estado.tmp"
_trava_arquivo = threading.Lock()

def _estado_inicial() -> dict[str, Any]:
    return {
        "erp_lancados": {},      # numero -> {"status": ..., "id_erp": ..., "tentativas": ...}
        "portal_aprovados": {},  # numero -> {"centro_custo": ..., "status": ..., "protocolo": ...}
        "desktop_lancados": [],  # lista de id_pagamento
    }

def _ler_json_seguro() -> dict[str, Any]:
    try:
        with open(ARQUIVO_ESTADO, mode="r", encoding="utf-8") as arquivo:
            dados_salvos = json.load(arquivo)
            if not isinstance(dados_salvos, dict):
                return _estado_inicial()
            estado_completo = _estado_inicial()
            estado_completo.update(dados_salvos)
            return estado_completo
    except (json.JSONDecodeError, OSError):
        return _estado_inicial()

def _gravar_json_atomico(estado: dict[str, Any]) -> None:
    ESTADO_DIR.mkdir(parents=True, exist_ok=True)
    with open(ARQUIVO_TEMPORARIO, mode="w", encoding="utf-8") as arquivo:
        json.dump(estado, arquivo, indent=2, ensure_ascii=False)
    ARQUIVO_TEMPORARIO.replace(ARQUIVO_ESTADO)

def carregar_estado() -> dict[str, Any]:
    ESTADO_DIR.mkdir(parents=True, exist_ok=True)
    with _trava_arquivo:
        return _ler_json_seguro()

def registrar_erp_lancado(
    estado: dict[str, Any],
    numero: str,
    status: str,
    id_erp: str,
    tentativas: int,
) -> None:
    with _trava_arquivo:
        estado["erp_lancados"][numero] = {
            "status": status,
            "id_erp": id_erp,
            "tentativas": tentativas,
        }
        _gravar_json_atomico(estado)

def registrar_portal_aprovado(
    estado: dict[str, Any],
    numero: str,
    centro_custo: str,
    status: str,
    protocolo: str,
) -> None:
    with _trava_arquivo:
        estado["portal_aprovados"][numero] = {
            "centro_custo": centro_custo,
            "status": status,
            "protocolo": protocolo,
        }
        _gravar_json_atomico(estado)

def registrar_desktop_lancado(estado: dict[str, Any], id_pagamento: str) -> None:
    with _trava_arquivo:
        if id_pagamento in estado["desktop_lancados"]:
            return
        estado["desktop_lancados"].append(id_pagamento)
        _gravar_json_atomico(estado)

def limpar_estado() -> None:
    with _trava_arquivo:
        if ARQUIVO_ESTADO.exists():
            ARQUIVO_ESTADO.unlink()
        if ARQUIVO_TEMPORARIO.exists():
            ARQUIVO_TEMPORARIO.unlink()
