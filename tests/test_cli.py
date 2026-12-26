import os
import pytest
from typer.testing import CliRunner

from datacenter.parsers.cli import app
from datacenter.parsers.cli import convert_string_to_range
from datacenter.client.ansible_client import Command

runner = CliRunner()


def test_convert_string_to_range():
    assert convert_string_to_range("1") == [1]
    assert convert_string_to_range("1-3") == [1, 2, 3]
    assert convert_string_to_range("1,3,5") == [1, 3, 5]
    assert convert_string_to_range("0-2,5") == [0, 1, 2, 5]


def test_command_builder():
    cmd = Command("Test Action")
    cmd += "echo hello"
    cmd += "echo world"
    assert cmd() == "echo hello && echo world"
    assert cmd.description == "Test Action"


def test_cli_help():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "Datacenter CLI" in result.output
    assert "status" in result.output
    assert "check" in result.output


def test_cli_check_env(monkeypatch):
    data_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data"))
    monkeypatch.setenv("DATACENTER_DATA_PATH", data_dir)
    result = runner.invoke(app, ["check"])
    assert result.exit_code == 0
    assert "loaded successfully" in result.output


def test_cli_status(monkeypatch):
    data_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data"))
    monkeypatch.setenv("DATACENTER_DATA_PATH", data_dir)
    result = runner.invoke(app, ["status"])
    assert result.exit_code == 0
    assert "Caloba Datacenter Infrastructure Overview" in result.output
