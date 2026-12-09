"""Basic logging utility for TrustDrive.

Usage:
    from utils.logger import configure_logging, get_logger

    configure_logging()                      # once, e.g. at program start
    log = get_logger(__name__)
    log.info("Simulation started")

All loggers live under the "trustdrive" namespace, so TrustDrive messages can
be controlled without touching other libraries' logging.
"""

import logging
import sys
from pathlib import Path
from typing import Optional, Union

ROOT_LOGGER_NAME = "trustdrive"
LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


def configure_logging(level: Union[int, str] = logging.INFO,
                      log_file: Optional[Union[str, Path]] = None) -> logging.Logger:
    """Set up console (and optional file) logging for TrustDrive.

    Safe to call more than once: old TrustDrive handlers are replaced, so
    messages are never printed twice.

    Args:
        level: Logging level, e.g. logging.INFO or "DEBUG".
        log_file: Optional path of a log file. Parent folders are created.
            Windows paths (e.g. r"data\\results\\run.log") work.

    Returns:
        The configured "trustdrive" logger.

    Raises:
        ValueError: if the level name is not a valid logging level.
        OSError: if the log file cannot be opened.
    """
    if isinstance(level, str):
        level = logging.getLevelName(level.upper())
        if not isinstance(level, int):
            raise ValueError("Invalid logging level name")

    logger = logging.getLogger(ROOT_LOGGER_NAME)
    logger.setLevel(level)

    # Close and remove handlers added by earlier calls.
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    formatter = logging.Formatter(LOG_FORMAT)

    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(formatter)
    logger.addHandler(console)

    if log_file is not None:
        path = Path(log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(path, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger


def get_logger(name: Optional[str] = None) -> logging.Logger:
    """Return a logger inside the "trustdrive" namespace.

    Args:
        name: Usually __name__. None returns the root TrustDrive logger.
    """
    if not name or name == ROOT_LOGGER_NAME:
        return logging.getLogger(ROOT_LOGGER_NAME)
    if name.startswith(ROOT_LOGGER_NAME + "."):
        return logging.getLogger(name)
    return logging.getLogger(f"{ROOT_LOGGER_NAME}.{name}")
