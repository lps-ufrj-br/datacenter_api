import pytest
from datacenter.parsers.cli import convert_string_to_range, convert_name_in_list, parse_host_pattern
from datacenter.parsers.vm import parse_vm_config, VMConfig
from datacenter.parsers.cluster import parse_cluster_config, parse_all_storages, ClusterConfig, StorageConfig
from datacenter.parsers.slurm import parse_slurm_partitions, parse_sinfo_output
from datacenter import get_cluster_config


def test_cli_parser_ranges():
    assert convert_string_to_range("51-54") == [51, 52, 53, 54]
    assert convert_string_to_range("10,20,30") == [10, 20, 30]
    assert convert_string_to_range("1-3,5") == [1, 2, 3, 5]


def test_cli_parser_host_patterns():
    assert parse_host_pattern("caloba51") == ["caloba51"]
    assert parse_host_pattern("caloba[51-53]") == ["caloba51", "caloba52", "caloba53"]
    assert parse_host_pattern("caloba10-12,20") == ["caloba10", "caloba11", "caloba12", "caloba20"]


def test_cli_parser_invalid_pattern():
    with pytest.raises(ValueError):
        parse_host_pattern("12345")


def test_vm_parser():
    config = get_cluster_config()
    vm_cfg = parse_vm_config("caloba60", config)
    assert isinstance(vm_cfg, VMConfig)
    assert vm_cfg.name == "caloba60"
    assert vm_cfg.vmid == 360
    assert vm_cfg.cores == 10
    assert vm_cfg.ip_address == "10.1.1.60"


def test_cluster_parser():
    config = get_cluster_config()
    c_cfg = parse_cluster_config("gpu", config)
    assert isinstance(c_cfg, ClusterConfig)
    assert c_cfg.name == "gpu"
    assert c_cfg.ip_address == "10.1.1.101"

    storages = parse_all_storages(config)
    assert len(storages) >= 1
    assert isinstance(storages[0], StorageConfig)
    assert storages[0].name == "storage01"


def test_slurm_parser_partitions():
    config = get_cluster_config()
    partitions = parse_slurm_partitions(config)
    assert "gpu" in partitions
    assert "cpu" in partitions
    assert "cpu-large" in partitions

    assert "caloba60" in partitions["gpu"].nodes
    assert "caloba11" in partitions["cpu"].nodes
    assert "caloba50" in partitions["cpu-large"].nodes


def test_slurm_parser_sinfo():
    mock_sinfo = """caloba60|gpu*|IDLE|10|28672|none
caloba61|gpu*|ALLOCATED|10|28672|none
caloba10|cpu|DOWN|5|28672|Node ping failed
"""
    nodes = parse_sinfo_output(mock_sinfo)
    assert len(nodes) == 3
    assert nodes[0].node_name == "caloba60"
    assert nodes[0].partition == "gpu"
    assert nodes[0].state == "IDLE"
    assert nodes[0].cpus == 10
    assert nodes[2].state == "DOWN"
    assert nodes[2].reason == "Node ping failed"
