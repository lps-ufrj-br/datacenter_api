import json
from unittest.mock import MagicMock

import pytest

from datacenter.client.ansible_client import RemoteCommandResult
from datacenter.tools.config import load_tools_catalog
from datacenter.tools.manager import ToolsSyncManager


def test_load_default_tools_catalog():
    catalog = load_tools_catalog()
    for expected in ("authenticator", "openvpn", "slurmcontrol", "bastion", "domain", "worknode", "hostnode"):
        assert expected in catalog.components
        spec = catalog.components[expected]
        assert spec.make_target == "setup-tools"
        assert len(spec.search_paths) >= 1

    updatable = sorted(name for name, spec in catalog.components.items() if spec.update_target)
    assert updatable == ["hostnode", "slurmcontrol", "worknode"]
    assert catalog.components["hostnode"].hosts == "hostnodes"


def test_tools_sync_handles_updated_dirty_and_unreachable():
    mock_ansible = MagicMock()
    mock_ansible.run_remote_command.return_value = {
        "caloba10": RemoteCommandResult(
            host="caloba10",
            rc=0,
            stdout=json.dumps({
                "repo_path": "/root/worknode",
                "commit_before": "aaa1111",
                "commit_after": "bbb2222",
                "dirty": False,
                "cloned": False,
                "setup_tools_ran": True,
                "setup_tools_ok": True,
                "status": "UPDATED",
                "error": None,
            }),
        ),
        "caloba11": RemoteCommandResult(
            host="caloba11",
            rc=0,
            stdout=json.dumps({
                "repo_path": "/root/worknode",
                "commit_before": "aaa1111",
                "commit_after": "aaa1111",
                "dirty": True,
                "status": "DIRTY_SKIPPED",
                "error": "Working tree has local modifications",
            }),
        ),
        "caloba12": RemoteCommandResult(
            host="caloba12",
            rc=255,
            stderr="SSH timeout",
            unreachable=True,
        ),
    }

    mgr = ToolsSyncManager(ansible_client=mock_ansible)
    results = mgr.sync(component="worknode")

    by_host = {r.host: r for r in results}
    assert by_host["caloba10"].status == "UPDATED"
    assert by_host["caloba10"].setup_tools_ok is True
    assert by_host["caloba11"].status == "DIRTY_SKIPPED"
    assert by_host["caloba12"].status == "UNREACHABLE"


def test_tools_sync_unknown_component_raises():
    mgr = ToolsSyncManager(ansible_client=MagicMock())
    with pytest.raises(ValueError, match="Unknown component"):
        mgr.sync(component="nonexistent")


def test_tools_update_runs_only_supported_components():
    mock_ansible = MagicMock()
    mock_ansible.run_remote_command.return_value = {
        "caloba10": RemoteCommandResult(
            host="caloba10",
            rc=0,
            stdout=json.dumps({
                "repo_path": "/root/worknode",
                "commit_before": "aaa1111",
                "commit_after": "bbb2222",
                "dirty": False,
                "cloned": False,
                "setup_tools_ran": True,
                "setup_tools_ok": True,
                "status": "UPDATED",
                "error": None,
            }),
        )
    }

    mgr = ToolsSyncManager(ansible_client=mock_ansible)
    rows = mgr.update(update_all=True)

    called_hosts = [call.kwargs["hosts"] for call in mock_ansible.run_remote_command.call_args_list]
    assert called_hosts == ["slurmctld", "vm", "hostnodes"]
    for call in mock_ansible.run_remote_command.call_args_list:
        assert "SKIP_GIT_PULL=1 make update" in call.kwargs["command"]
    assert len(rows) == 3


def test_tools_update_rejects_unsupported_component():
    mgr = ToolsSyncManager(ansible_client=MagicMock())
    for unsupported in ("authenticator", "openvpn", "domain", "bastion"):
        with pytest.raises(ValueError, match="not enabled for `play tools update`"):
            mgr.update(component=unsupported)
