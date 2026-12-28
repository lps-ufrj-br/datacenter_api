from unittest.mock import MagicMock, patch
import pytest

from datacenter.client.ansible_client import AnsibleClient, Command


@pytest.fixture
def mock_ansible_runner():
    with patch("ansible_runner.run") as mock_run:
        res = MagicMock()
        res.status = "successful"
        mock_run.return_value = res
        yield mock_run


def test_command_builder():
    cmd = Command("test")
    cmd += "echo 1"
    cmd += "echo 2"
    assert cmd() == "echo 1 && echo 2"
    assert str(cmd) == "echo 1 && echo 2"


def test_command_single_arg_fallback():
    cmd = Command("qm stop 311")
    assert cmd() == "qm stop 311"
    assert str(cmd) == "qm stop 311"


def test_ansible_client_run_playbook(mock_ansible_runner):
    client = AnsibleClient()
    ok = client.run_playbook("ping.yaml", "gpu")
    assert ok is True
    assert mock_ansible_runner.called
    call_kwargs = mock_ansible_runner.call_args[1]
    assert call_kwargs["extravars"]["target_hosts"] == "gpu"
    assert "hosts" not in call_kwargs["extravars"]


def test_ansible_client_no_hosts_matched_returns_false():
    with patch("ansible_runner.run") as mock_run:
        res = MagicMock()
        res.status = "successful"
        res.stats = {"ok": {}, "changed": {}, "processed": {}}
        mock_run.return_value = res

        client = AnsibleClient()
        ok = client.run_playbook("configure_network.yaml", "nonexistent-host")
        assert ok is False


def test_ansible_client_run_playbook_dry_run(mock_ansible_runner):
    client = AnsibleClient()
    ok = client.run_playbook("ping.yaml", "gpu", dry_run=True)
    assert ok is True
    assert not mock_ansible_runner.called


def test_ansible_client_run_shell(mock_ansible_runner):
    client = AnsibleClient()
    cmd = Command("test")
    cmd += "uptime"
    ok = client.run_shell("caloba-v01", cmd)
    assert ok is True
    assert mock_ansible_runner.called
    call_kwargs = mock_ansible_runner.call_args[1]
    assert call_kwargs["playbook"].endswith("shell.yaml")
    assert call_kwargs["extravars"]["command"] == "uptime"
    assert "ansible_become_pass" in call_kwargs["extravars"]
    assert call_kwargs["envvars"]["ANSIBLE_FORKS"] == "30"
    assert call_kwargs["envvars"]["ANSIBLE_TIMEOUT"] == "10"
    assert call_kwargs["envvars"]["ANSIBLE_SSH_RETRIES"] == "1"


def test_ansible_client_env_overrides(monkeypatch, mock_ansible_runner):
    monkeypatch.setenv("ANSIBLE_FORKS", "12")
    monkeypatch.setenv("ANSIBLE_TIMEOUT", "5")
    client = AnsibleClient()
    client.run_playbook("ping.yaml", "vm")
    envvars = mock_ansible_runner.call_args[1]["envvars"]
    assert envvars["ANSIBLE_FORKS"] == "12"
    assert envvars["ANSIBLE_TIMEOUT"] == "5"


def test_ansible_client_event_handler_logs_unreachable_and_ok():
    client = AnsibleClient()
    with patch("datacenter.client.ansible_client.logger") as mock_logger:
        client._event_handler({
            "event": "runner_on_unreachable",
            "event_data": {"host": "caloba10", "res": {"msg": "Connection timed out\nextra"}},
        })
        client._event_handler({
            "event": "runner_on_ok",
            "event_data": {"host": "caloba11", "task": "Update munge key on nodes..."},
        })
        client._event_handler({
            "event": "runner_on_ok",
            "event_data": {"host": "caloba11", "task": "Gathering Facts"},
        })
        assert mock_logger.warning.called
        assert "UNREACHABLE caloba10" in mock_logger.warning.call_args[0][0]
        assert mock_logger.success.call_count == 1
        assert "OK caloba11" in mock_logger.success.call_args[0][0]
