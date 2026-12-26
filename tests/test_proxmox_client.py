from unittest.mock import MagicMock, patch
import pytest

from datacenter.client.proxmox_client import ProxmoxClient
from datacenter.proxmox.vm import VM


@pytest.fixture
def mock_proxmox_api():
    """Mock the underlying ProxmoxAPI calls."""
    with patch("datacenter.client.proxmox_client.ProxmoxAPI") as mock_api_cls:
        mock_instance = MagicMock()
        mock_api_cls.return_value = mock_instance
        # Reset singleton cache
        ProxmoxClient._instances.clear()
        yield mock_instance


def test_proxmox_client_singleton(mock_proxmox_api):
    client1 = ProxmoxClient.get_client("10.1.1.101")
    client2 = ProxmoxClient.get_client("10.1.1.101")
    assert client1 is client2


def test_proxmox_client_wait_for_task_success(mock_proxmox_api):
    client = ProxmoxClient.get_client("10.1.1.101")
    
    # Configure task polling mock
    mock_proxmox_api.nodes.return_value.tasks.return_value.status.get.return_value = {
        "status": "stopped",
        "exitstatus": "OK"
    }

    ok = client.wait_for_task("caloba-v01", "UPID:caloba-v01:00001:mock", timeout=5, poll_interval=0.01)
    assert ok is True


def test_proxmox_client_wait_for_task_failure(mock_proxmox_api):
    client = ProxmoxClient.get_client("10.1.1.101")
    
    mock_proxmox_api.nodes.return_value.tasks.return_value.status.get.return_value = {
        "status": "stopped",
        "exitstatus": "ERROR: disk full"
    }

    ok = client.wait_for_task("caloba-v01", "UPID:caloba-v01:00002:mock", timeout=5, poll_interval=0.01)
    assert ok is False


def test_vm_live_status_running(mock_proxmox_api):
    mock_proxmox_api.nodes.return_value.qemu.return_value.status.current.get.return_value = {
        "status": "running",
        "cpu": 0.155,
        "mem": 4 * 1024 * 1024 * 1024,
        "maxmem": 16 * 1024 * 1024 * 1024,
        "uptime": 3600,
        "pid": 12345,
    }

    vm = VM("caloba60")
    live = vm.get_live_status()

    assert live["status"] == "RUNNING"
    assert live["cpu"] == 15.5
    assert live["memory_used_mb"] == 4096
    assert live["memory_max_mb"] == 16384
    assert live["uptime"] == 3600


def test_vm_start_and_stop_via_api(mock_proxmox_api):
    mock_proxmox_api.nodes.return_value.qemu.return_value.status.start.post.return_value = "UPID:start"
    mock_proxmox_api.nodes.return_value.qemu.return_value.status.stop.post.return_value = "UPID:stop"
    mock_proxmox_api.nodes.return_value.tasks.return_value.status.get.return_value = {
        "status": "stopped",
        "exitstatus": "OK"
    }

    vm = VM("caloba60")
    assert vm.start() is True
    assert vm.stop() is True


def test_vm_connects_directly_to_host_node_ip(mock_proxmox_api):
    assert ProxmoxClient.resolve_node_ip("caloba-v13") == "10.1.1.113"
    vm = VM("caloba11")
    assert vm.host_node == "caloba-v13"
    assert vm.pve_client.host == "10.1.1.113"


def test_vm_configure_network_passes_clean_unquoted_params(mock_proxmox_api):
    vm = VM("caloba11", base_ip="10.1.1.10", base_host="slurm-node")
    with patch.object(vm.ansible, "run_playbook", return_value=True) as mock_run:
        ok = vm.configure_network()
        assert ok is True
        script, host, params = mock_run.call_args[0]
        assert script == "configure_network.yaml"
        assert host == "slurm-node"
        assert params["ip_address"] == "10.1.1.11"
        assert params["ansible_host"] == "10.1.1.10"
        assert not params["command"].startswith("'")
        assert not params["command"].endswith("'")


def test_vm_destroy_uses_hyphenated_proxmox_param(mock_proxmox_api):
    mock_proxmox_api.nodes.return_value.qemu.return_value.status.stop.post.return_value = "UPID:stop"
    mock_proxmox_api.nodes.return_value.qemu.return_value.delete.return_value = "UPID:delete"
    mock_proxmox_api.nodes.return_value.tasks.return_value.status.get.return_value = {
        "status": "stopped",
        "exitstatus": "OK",
    }

    vm = VM("caloba22")
    assert vm.destroy() is True
    mock_proxmox_api.nodes.return_value.qemu.return_value.delete.assert_called_once_with(
        **{"purge": 1, "destroy-unreferenced-disks": 1}
    )
