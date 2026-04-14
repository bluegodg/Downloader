from __future__ import annotations

import logging
from pathlib import Path

from app.config import APP_LOG_FILE

_LOG_FORMAT = '%(asctime)s [%(levelname)s] %(name)s: %(message)s'


def configure_logging(log_file: Path = APP_LOG_FILE) -> logging.Logger:
    logger = logging.getLogger('downloader')
    logger.setLevel(logging.INFO)
    logger.propagate = False

    target = log_file.resolve()
    if any(
        isinstance(handler, logging.FileHandler) and Path(handler.baseFilename).resolve() == target
        for handler in logger.handlers
    ):
        return logger

    target.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(_LOG_FORMAT)

    file_handler = logging.FileHandler(target, encoding='utf-8')
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    return logger


def get_logger(name: str) -> logging.Logger:
    configure_logging()
    return logging.getLogger(f'downloader.{name}')
