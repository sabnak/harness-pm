"""
Command-line interface entrypoint for harness-pm.
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
import sys

from harness_pm.core.Config import Config
from harness_pm.core.container.DIContainer import DIContainer
from harness_pm.core.container.DefaultInstaller import DefaultInstaller
from harness_pm.domain.exceptions import HarnessPmError


DEFAULT_HOME_DIR_NAME = ".harness-pm"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """
    Parse command-line arguments

    :param argv:
        Optional argument list (defaults to sys.argv[1:])
    :return:
        Parsed argparse namespace
    """
    parser = argparse.ArgumentParser(
        prog="harness-pm",
        description="Declarative project-oriented AI plugin manager.",
    )
    parser.add_argument(
        "command",
        nargs="?",
        default="sync",
        choices=("sync",),
        help="Action to execute (default: sync)",
    )
    parser.add_argument(
        "--home",
        type=Path,
        default=Path.home() / DEFAULT_HOME_DIR_NAME,
        help="Path to harness-pm config/cache directory (default: ~/.harness-pm)",
    )
    return parser.parse_args(argv)


def _create_cli_logger() -> tuple[logging.Logger, logging.Handler]:
    """
    Configure stdout logger for CLI delivery and return logger with attached handler

    :return:
        Tuple of (logger, stdout_handler)
    """
    cli_logger = logging.getLogger("harness_pm")
    cli_logger.setLevel(logging.INFO)
    cli_logger.propagate = False
    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(logging.INFO)
    handler.setFormatter(logging.Formatter("%(message)s"))
    cli_logger.addHandler(handler)
    return cli_logger, handler


def main(argv: list[str] | None = None) -> None:
    """
    CLI entry point for harness-pm

    :param argv:
        Optional command-line arguments
    :return:
    """
    args = parse_args(argv)
    config = Config(home_dir=args.home.expanduser())
    cli_logger, handler = _create_cli_logger()
    container = DIContainer()
    try:
        DefaultInstaller(container, config, logger=cli_logger).install()
        container.plugin_service().sync()
    except HarnessPmError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    finally:
        container.unwire()
        cli_logger.removeHandler(handler)
        handler.close()


if __name__ == "__main__":
    main()
