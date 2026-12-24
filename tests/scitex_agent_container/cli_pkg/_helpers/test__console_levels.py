"""Each output style maps to the scitex-logging level its prefix promises."""

from __future__ import annotations

import subprocess
import sys

import scitex_logging

from scitex_agent_container.cli_pkg._helpers._console import _STYLE_TO_LEVEL


def test_red_renders_as_erro_not_fail():
    # Arrange: the doctrine names an unambiguous failure ERRO; FAIL is a
    # different level scitex-logging renders with a different prefix.
    expected = scitex_logging.ERROR
    # Act
    actual = _STYLE_TO_LEVEL["red"]
    # Assert
    assert actual == expected


def test_error_is_an_explicit_alias_for_red():
    # Arrange
    expected = scitex_logging.ERROR
    # Act
    actual = _STYLE_TO_LEVEL["error"]
    # Assert
    assert actual == expected


def test_fail_stays_available_for_a_failed_check():
    # Arrange
    expected = scitex_logging.FAIL
    # Act
    actual = _STYLE_TO_LEVEL["fail"]
    # Assert
    assert actual == expected


def test_success_renders_as_succ():
    # Arrange
    expected = scitex_logging.SUCCESS
    # Act
    actual = _STYLE_TO_LEVEL["success"]
    # Assert
    assert actual == expected


def test_warn_pulls_the_eye_at_warning_level():
    # Arrange
    expected = scitex_logging.WARNING
    # Act
    actual = _STYLE_TO_LEVEL["warn"]
    # Assert
    assert actual == expected


def test_info_is_visible_by_default():
    # Arrange
    expected = scitex_logging.INFO
    # Act
    actual = _STYLE_TO_LEVEL["info"]
    # Assert
    assert actual == expected


def test_dim_is_hidden_below_debug_verbosity():
    # Arrange: detail moved off the default path must not print by default.
    expected = scitex_logging.DEBUG
    # Act
    actual = _STYLE_TO_LEVEL["dim"]
    # Assert
    assert actual == expected


_EMBEDDING_PROGRAM = """
import logging, sys
logging.basicConfig(
    level=logging.INFO,
    handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(sys.argv[1])],
)
from scitex_agent_container.cli_pkg._helpers._console import system_msg
system_msg("agent started")
"""


def _embedded(tmp_path):
    """Run sac inside a program that logs to stdout and to a file."""
    log_file = tmp_path / "program.log"
    result = subprocess.run(
        [sys.executable, "-c", _EMBEDDING_PROGRAM, str(log_file)],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return result, log_file.read_text()


def test_embedded_message_stays_out_of_stdout(tmp_path):
    # Arrange
    # Act
    result, _log = _embedded(tmp_path)
    # Assert
    assert result.stdout == ""


def test_embedded_message_is_on_stderr_once(tmp_path):
    # Arrange
    # Act
    result, _log = _embedded(tmp_path)
    # Assert
    assert result.stderr.count("agent started") == 1


def test_embedded_message_is_still_in_the_log_file(tmp_path):
    # Arrange
    # Act
    _result, log = _embedded(tmp_path)
    # Assert
    assert log.count("agent started") == 1
