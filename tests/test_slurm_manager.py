from unittest.mock import MagicMock, patch
import pytest

from datacenter.slurm.manager import SlurmManager
from datacenter.client.ansible_client import AnsibleClient


@pytest.fixture
def mock_ansible_client():
    with patch.object(AnsibleClient, "run_shell", return_value=True) as mock_shell, \
         patch.object(AnsibleClient, "run_playbook", return_value=True) as mock_playbook:
        yield mock_shell, mock_playbook


def test_slurm_manager_ping(mock_ansible_client):
    mock_shell, mock_playbook = mock_ansible_client
    mgr = SlurmManager()
    assert mgr.ping() is True
    assert mock_playbook.call_count == 2


def test_slurm_manager_reconfigure(mock_ansible_client):
    mock_shell, mock_playbook = mock_ansible_client
    mgr = SlurmManager()
    assert mgr.reconfigure() is True
    assert mock_shell.called
    args = mock_shell.call_args[0]
    assert args[0] == "slurmctld"
    assert "scontrol reconfigure" in str(args[1])


def test_slurm_manager_drain_and_resume(mock_ansible_client):
    mock_shell, mock_playbook = mock_ansible_client
    mgr = SlurmManager()
    assert mgr.drain_node("caloba60", reason="GPU upgrade") is True
    assert "state=DRAIN" in str(mock_shell.call_args[0][1])

    assert mgr.resume_node("caloba60") is True
    assert "state=RESUME" in str(mock_shell.call_args[0][1])


def test_slurm_manager_apply_config(mock_ansible_client):
    mock_shell, mock_playbook = mock_ansible_client
    mgr = SlurmManager()
    assert mgr.apply_config() is True
    assert mock_playbook.called
    args, kwargs = mock_playbook.call_args
    script = kwargs.get("script") or (args[0] if len(args) > 0 else "")
    hosts = kwargs.get("hosts") or (args[1] if len(args) > 1 else "")
    extravars = kwargs.get("extravars", {})
    assert script == "slurm_apply_config.yaml"
    assert hosts == "slurmctld"
    assert "ClusterName=caloba" in extravars.get("slurm_conf_content", "")
    assert extravars.get("worker_hosts")


def test_slurm_spec_loading_and_rendering():
    import os
    from datacenter.parsers.slurm_config import expand_slurm_nodes, load_slurm_spec, render_slurm_conf

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec_path = os.path.join(base_dir, "data", "slurm.yaml")
    spec = load_slurm_spec(spec_path)

    assert spec.cluster_name == "caloba"
    assert spec.control_machine == "slurm-server"
    assert len(spec.nodes) >= 1
    assert len(spec.partitions) >= 1
    assert len(expand_slurm_nodes(spec)) >= 1

    rendered = render_slurm_conf(spec)
    assert f"ClusterName={spec.cluster_name}" in rendered
    assert f"SlurmctldHost={spec.control_machine}" in rendered
    assert f"PartitionName={spec.partitions[0].name}" in rendered
    assert f"NodeName={spec.nodes[0].name}" in rendered


def test_load_slurm_spec_rejects_cluster_json():
    import os
    from datacenter.parsers.slurm_config import load_slurm_spec

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cluster_json = os.path.join(base_dir, "data", "cluster.json")

    with pytest.raises(ValueError, match="missing or empty required section"):
        load_slurm_spec(cluster_json)


def test_expand_slurm_nodes_patterns():
    from datacenter.parsers.slurm_config import (
        SlurmClusterSpec,
        SlurmNodeDefinition,
        SlurmPartitionDefinition,
        expand_slurm_nodes,
    )

    spec = SlurmClusterSpec(
        cluster_name="caloba",
        control_machine="slurm-server",
        config={"slurm_user": "slurm"},
        nodes=[
            SlurmNodeDefinition(name="caloba[10-12]", cpus=10, real_memory=28000),
            SlurmNodeDefinition(name="caloba50", cpus=48, real_memory=120000),
        ],
        partitions=[SlurmPartitionDefinition(name="cpu", nodes="caloba[10-12]")],
    )
    assert expand_slurm_nodes(spec) == ["caloba10", "caloba11", "caloba12", "caloba50"]
