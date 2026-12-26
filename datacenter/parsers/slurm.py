from typing import Dict, List, Any, Optional
import typer
from rich.console import Console
from rich.table import Table

from datacenter.parsers.slurm_config import (
    SlurmPartition,
    SlurmNodeStatus,
    parse_slurm_partitions,
    parse_sinfo_output,
)

console = Console()

CONTEXT_SETTINGS = {"help_option_names": ["-h", "--help"]}

slurm_app = typer.Typer(
    help="SLURM cluster management operations (queue services, munge keys, and compute nodes).",
    no_args_is_help=True,
    context_settings=CONTEXT_SETTINGS,
)


# ---------------------------------------------------------------------------
# CLI Commands for Slurm
# ---------------------------------------------------------------------------

@slurm_app.command("restart", help="Restart and synchronize SLURM control and node services.")
def slurm_restart(
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    from datacenter.slurm.manager import SlurmManager
    slurm = SlurmManager(dry_run=dry_run, verbose=verbose)
    slurm.restart()


@slurm_app.command("apply", help="Compile and inject SLURM YAML/JSON configuration, validate syntax, and reconfigure cluster.")
def slurm_apply(
    file: Optional[str] = typer.Option(
        None,
        "-f",
        "--file",
        help="Path to YAML or JSON specification file (defaults to data/slurm.yaml).",
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    from datacenter.slurm.manager import SlurmManager
    slurm = SlurmManager(dry_run=dry_run, verbose=verbose)
    ok = slurm.apply_config(spec_file=file)
    if ok:
        console.print("[bold green]✔ SLURM configuration applied and validated successfully![/bold green]")
    else:
        console.print("[bold red]✘ Failed to apply SLURM configuration.[/bold red]")
        raise typer.Exit(code=1)


@slurm_app.command("render", help="Render compiled slurm.conf locally to stdout for inspection.")
def slurm_render(
    file: Optional[str] = typer.Option(
        None,
        "-f",
        "--file",
        help="Path to YAML or JSON specification file (defaults to data/slurm.yaml).",
    ),
) -> None:
    import os
    from datacenter.parsers.slurm_config import load_slurm_spec, render_slurm_conf

    if file is None:
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        file = os.path.join(base_dir, "data", "slurm.yaml")

    spec = load_slurm_spec(file)
    content = render_slurm_conf(spec)
    console.print(content)


@slurm_app.command("reconfigure", help="Reload SLURM configuration across the cluster without downtime.")
def slurm_reconfigure(
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    from datacenter.slurm.manager import SlurmManager
    slurm = SlurmManager(dry_run=dry_run, verbose=verbose)
    slurm.reconfigure()


@slurm_app.command("ping", help="Ping all SLURM master and worker nodes via Ansible.")
def slurm_ping(
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    from datacenter.slurm.manager import SlurmManager
    slurm = SlurmManager(dry_run=dry_run, verbose=verbose)
    slurm.ping()


@slurm_app.command("drain", help="Put a SLURM compute node into DRAIN state for maintenance.")
def slurm_drain(
    node: str = typer.Option(..., "-n", "--node", help="Compute node name (e.g. 'caloba60')."),
    reason: str = typer.Option("Maintenance", "-r", "--reason", help="Reason for draining node."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    from datacenter.slurm.manager import SlurmManager
    slurm = SlurmManager(dry_run=dry_run, verbose=verbose)
    slurm.drain_node(node, reason=reason)


@slurm_app.command("resume", help="Resume a drained SLURM compute node back into the active queue.")
def slurm_resume(
    node: str = typer.Option(..., "-n", "--node", help="Compute node name (e.g. 'caloba60')."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    from datacenter.slurm.manager import SlurmManager
    slurm = SlurmManager(dry_run=dry_run, verbose=verbose)
    slurm.resume_node(node)


@slurm_app.command("partitions", help="Display SLURM partitions and mapped compute nodes.")
def slurm_partitions() -> None:
    from datacenter import get_cluster_config
    config = get_cluster_config()
    partitions = parse_slurm_partitions(config)

    t_part = Table(title="SLURM Partition Mappings", show_header=True, header_style="bold green")
    t_part.add_column("Partition", style="cyan bold")
    t_part.add_column("Default", style="yellow")
    t_part.add_column("Nodes Count", style="white")
    t_part.add_column("Node List", style="magenta")

    for pname, pinfo in partitions.items():
        node_str = f"{pinfo.nodes[0]}..{pinfo.nodes[-1]}" if len(pinfo.nodes) > 1 else (pinfo.nodes[0] if pinfo.nodes else "None")
        t_part.add_row(
            pname,
            "YES" if pinfo.default else "NO",
            str(len(pinfo.nodes)),
            node_str,
        )
    console.print(t_part)

__all__ = ["slurm_app", "SlurmPartition", "SlurmNodeStatus", "parse_slurm_partitions", "parse_sinfo_output"]
