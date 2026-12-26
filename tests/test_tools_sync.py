import json
from unittest.mock import MagicMock

import pytest

from datacenter.client.ansible_client import RemoteCommandResult
from datacenter.tools.config import load_tools_catalog
from datacenter.tools.manager import ToolsSyncManager


def test_load_default_tools_catalog():
    catalog = load_tools_catalog()
    for expected in ("authenticator", "openvpn", "slurmcontrol", "bastion", "domain", "worknode"):
        assert expected in catalog.components
        spec = catalog.components[expected]
        assert spec.make_target == "setup-tools"
        assert len(spec.search_paths) >= 1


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
