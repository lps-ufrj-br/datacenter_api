from dataclasses import dataclass, field
from typing import Dict, List, Any


@dataclass
class ClusterConfig:
    """Strongly typed representation of a Proxmox hypervisor cluster configuration."""
    name: str
    host: str
    ip_address: str
    nodes: List[str] = field(default_factory=list)


@dataclass
class StorageConfig:
    """Strongly typed representation of an NFS storage pool."""
    name: str
    server: str
    path: str
    content: str = "iso,backup,images"


def parse_cluster_config(cluster_name: str, raw_dict: Dict[str, Any]) -> ClusterConfig:
    if cluster_name not in raw_dict.get("cluster", {}):
        raise KeyError(f"Cluster '{cluster_name}' not defined in cluster configuration.")

    data = raw_dict["cluster"][cluster_name]
    return ClusterConfig(
        name=cluster_name,
        host=data.get("host"),
        ip_address=data.get("ip_address"),
        nodes=list(data.get("nodes", {}).keys()),
    )


def parse_all_storages(raw_dict: Dict[str, Any]) -> List[StorageConfig]:
    storages = []
    for name, data in raw_dict.get("storage", {}).items():
        storages.append(
            StorageConfig(
                name=name,
                server=data.get("server"),
                path=data.get("path"),
                content=data.get("content", "iso,backup,images"),
            )
        )
    return storages
