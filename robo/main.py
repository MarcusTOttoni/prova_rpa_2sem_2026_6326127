import logging
import sys
from typing import Callable

from config.settings import Config, carregar_config, exibir_config
from modules.estado import limpar_estado
from modules.logger import configurar_logger
from modules.lotes import processar_lotes
from modules.desktop import executar_erp_desktop
from modules.catalogo import raspar_catalogo
from modules.faturas import processar_faturas
from modules.erp import lancar_faturas_erp
from modules.portal import executar_portal
from modules.notificacao import enviar_resumo_email


def _executar_catalogo(configuracao: Config, logger: logging.Logger) -> None:
    raspar_catalogo(configuracao, logger)

def _executar_desktop(configuracao: Config, logger: logging.Logger) -> None:
    executar_erp_desktop(configuracao, logger)


def _comando_nao_implementado(nome_etapa: str) -> Callable[[Config, logging.Logger], None]:
    def _executar(configuracao: Config, logger: logging.Logger) -> None:
        logger.warning(f"Etapa '{nome_etapa}' ainda não implementada.")
    return _executar


def _executar_config(configuracao: Config, logger: logging.Logger) -> None:
    exibir_config(configuracao)


def _executar_lote(configuracao: Config, logger: logging.Logger) -> None:
    processar_lotes(configuracao, logger)


def _executar_faturas(configuracao: Config, logger: logging.Logger) -> None:
    processar_faturas(configuracao, logger)

def _executar_erp(configuracao: Config, logger: logging.Logger) -> None:
    lancar_faturas_erp(configuracao, logger)

def _executar_portal(configuracao: Config, logger: logging.Logger) -> None:
    executar_portal(configuracao, logger)

def _executar_email(configuracao: Config, logger: logging.Logger) -> None:
    enviar_resumo_email(configuracao, logger)



def _construir_mapa_comandos() -> dict[str, Callable[[Config, logging.Logger], None]]:
    return {
        "config": _executar_config,
        "lote": _executar_lote,
        "desktop": _comando_nao_implementado("desktop"),
        "catalogo": _comando_nao_implementado("catalogo"),
        "faturas": _comando_nao_implementado("faturas"),
        "erp": _comando_nao_implementado("erp"),
        "portal": _comando_nao_implementado("portal"),
        "email": _comando_nao_implementado("email"),
        "desktop": _executar_desktop,
        "catalogo": _executar_catalogo,
        "faturas": _executar_faturas,
        "erp": _executar_erp,
        "portal": _executar_portal,
        "email": _executar_email,
    }


def _executar_tudo(
    comandos: dict[str, Callable[[Config, logging.Logger], None]],
    configuracao: Config,
    logger: logging.Logger,
    deve_limpar_estado: bool,
) -> None:
    if deve_limpar_estado:
        limpar_estado()
        logger.info("Estado anterior removido (--limpar-estado).")

    ordem_execucao = ["lote", "catalogo", "faturas", "erp", "portal", "email"]
    for etapa in ordem_execucao:
        logger.info(f"=== Iniciando etapa: {etapa} ===")
        comandos[etapa](configuracao, logger)


def _despachar_comando(
    comando: str,
    argumentos: list[str],
    comandos: dict[str, Callable[[Config, logging.Logger], None]],
    configuracao: Config,
    logger: logging.Logger,
) -> int:
    if comando == "tudo":
        deve_limpar = "--limpar-estado" in argumentos
        _executar_tudo(comandos, configuracao, logger, deve_limpar)
        return 0

    acao = comandos.get(comando)
    if acao is None:
        logger.error(f"Comando inválido: '{comando}'.")
        return 1

    acao(configuracao, logger)
    return 0


def _mostrar_opcoes_menu(opcoes: dict[str, str]) -> None:
    print("\n=== MENU CONTAFACIL RPA ===")
    for numero, nome in opcoes.items():
        print(f"{numero} - {nome}")
    print("0 - Sair")


def _executar_opcao_menu(
    comando_escolhido: str,
    comandos: dict[str, Callable[[Config, logging.Logger], None]],
    configuracao: Config,
    logger: logging.Logger,
) -> None:
    try:
        _despachar_comando(comando_escolhido, [], comandos, configuracao, logger)
    except Exception as erro:
        logger.exception(f"Erro ao executar '{comando_escolhido}' no menu: {erro}")


def _executar_menu_interativo(
    comandos: dict[str, Callable[[Config, logging.Logger], None]],
    configuracao: Config,
    logger: logging.Logger,
) -> int:
    opcoes = {
        "1": "config",
        "2": "lote",
        "3": "desktop",
        "4": "catalogo",
        "5": "faturas",
        "6": "erp",
        "7": "portal",
        "8": "email",
        "9": "tudo",
    }

    while True:
        _mostrar_opcoes_menu(opcoes)
        escolha = input("Escolha uma opção: ").strip()
        if escolha == "0":
            print("Encerrando robô.")
            return 0

        comando_escolhido = opcoes.get(escolha)
        if comando_escolhido is None:
            print("Opção inválida. Tente novamente.")
            continue

        _executar_opcao_menu(comando_escolhido, comandos, configuracao, logger)


def main() -> int:
    logger: logging.Logger | None = None
    try:
        configuracao = carregar_config()
        logger = configurar_logger(configuracao.BOT_NAME)
        comandos = _construir_mapa_comandos()

        if len(sys.argv) == 1:
            return _executar_menu_interativo(comandos, configuracao, logger)

        comando = sys.argv[1].strip().lower()
        argumentos_extras = sys.argv[2:]
        return _despachar_comando(comando, argumentos_extras, comandos, configuracao, logger)
    except KeyboardInterrupt:
        print("\nExecução interrompida pelo usuário.")
        return 130
    except Exception as erro:
        if logger is not None:
            logger.exception(f"Falha fatal na execução: {erro}")
        else:
            print(f"Falha fatal na inicialização: {erro}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

