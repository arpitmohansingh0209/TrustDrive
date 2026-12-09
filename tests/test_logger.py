"""Tests for utils.logger."""

import logging

import pytest

from utils.logger import configure_logging, get_logger


def test_get_logger_uses_trustdrive_namespace():
    assert get_logger().name == "trustdrive"
    assert get_logger("simulator.engine").name == "trustdrive.simulator.engine"
    assert get_logger("trustdrive.faults").name == "trustdrive.faults"


def test_configure_logging_does_not_duplicate_handlers():
    configure_logging()
    logger = configure_logging()
    assert len(logger.handlers) == 1


def test_log_file_is_written(tmp_path):
    log_file = tmp_path / "logs" / "run.log"       # parent folder does not exist yet
    logger = configure_logging(level="DEBUG", log_file=log_file)
    get_logger("tests").info("hello trustdrive")
    for handler in logger.handlers:
        handler.flush()
    assert "hello trustdrive" in log_file.read_text(encoding="utf-8")
    configure_logging()                            # release the file (needed on Windows)


def test_invalid_level_name_rejected():
    with pytest.raises(ValueError):
        configure_logging(level="LOUD")
    configure_logging(level=logging.INFO)
