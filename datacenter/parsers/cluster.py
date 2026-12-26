from dataclasses import dataclass, field
from typing import Dict, List, Any
import typer
from rich.console import Console

console = Console()

CONTEXT_SETTINGS = {"help_option_names": ["-h", "--help"]}

cluster_app = typer.Typer(
    help="Proxmox VE cluster management operations (create, reboot, ping, and destroy).",
    no_args_is_help=True,
    context_settings=CONTEXT_SETTINGS,
)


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


# ---------------------------------------------------------------------------
# CLI Commands for Proxmox Cluster
# ---------------------------------------------------------------------------

@cluster_app.command("create", help="Create and configure a new Proxmox cluster.")
def cluster_create(
    name: str = typer.Option(..., "-n", "--name", help="Cluster name as defined in cluster.json."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    from datacenter.proxmox.cluster import Cluster
    cluster = Cluster(name, dry_run=dry_run, verbose=verbose)
    cluster.create()


@cluster_app.command("reboot", help="Reboot all nodes in the specified cluster.")
def cluster_reboot(
    name: str = typer.Option(..., "-n", "--name", help="Cluster name as defined in cluster.json."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    from datacenter.proxmox.cluster import Cluster
    cluster = Cluster(name, dry_run=dry_run, verbose=verbose)
    cluster.reboot()


@cluster_app.command("ping", help="Ping all hosts belonging to the specified cluster.")
def cluster_ping(
    name: str = typer.Option(..., "-n", "--name", help="Cluster name as defined in cluster.json."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    from datacenter.proxmox.cluster import Cluster
    cluster = Cluster(name, dry_run=dry_run, verbose=verbose)
    cluster.ping()


@cluster_app.command("destroy", help="Destroy the specified cluster configuration.")
def cluster_destroy(
    name: str = typer.Option(..., "-n", "--name", help="Cluster name as defined in cluster.json."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    from datacenter.proxmox.cluster import Cluster
    cluster = Cluster(name, dry_run=dry_run, verbose=verbose)
    cluster.destroy()

__all__ = ["cluster_app", "ClusterConfig", "StorageConfig", "parse_cluster_config", "parse_all_storages"]
