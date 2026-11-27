"""Centralized logging setup for the Regulatory Compliance Copilot."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

_LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
_ROOT_LOGGER_NAME = "compliance_copilot"


def setup_logging(log_level: str | None = None, log_file: Path | None = None) -> logging.Logger:
    """Configure console and rotating file logging without duplicating handlers."""
    from config.settings import get_settings

    settings = get_settings()
    resolved_level_name = (log_level or settings.log_level).upper()
    level = getattr(logging, resolved_level_name, logging.INFO)

    target_log_file = log_file or (settings.logs_directory / "app.log")
    target_log_file.parent.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(_ROOT_LOGGER_NAME)
    logger.setLevel(level)
    logger.propagate = False

    if logger.handlers:
        for handler in logger.handlers:
            handler.setLevel(level)
        return logger

    formatter = logging.Formatter(fmt=_LOG_FORMAT, datefmt=_DATE_FORMAT)

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(level)
    stream_handler.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        filename=target_log_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)

    logger.addHandler(stream_handler)
    logger.addHandler(file_handler)
    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the application root logger."""
    setup_logging()
    clean_name = name.strip() or "app"
    if clean_name.startswith(_ROOT_LOGGER_NAME):
        return logging.getLogger(clean_name)
    return logging.getLogger(f"{_ROOT_LOGGER_NAME}.{clean_name}")
