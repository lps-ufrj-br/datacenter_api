#!/usr/bin/env python3

from typing import List, Optional
import typer
from rich.console import Console
from rich.table import Table

from datacenter import get_cluster_config, get_host_path
from datacenter.parsers.cli_utils import convert_string_to_range, convert_name_in_list, parse_host_pattern
from datacenter.parsers.cluster import cluster_app, parse_all_storages
from datacenter.parsers.vm import vm_app
from datacenter.parsers.slurm import slurm_app
from datacenter.parsers.user import user_app
from datacenter.parsers.auth import auth_app
from datacenter.parsers.vpn import vpn_app
from datacenter.parsers.tools import tools_app
from datacenter.parsers.notify import notify_app
from datacenter.proxmox.vm import VM

console = Console()

CONTEXT_SETTINGS = {"help_option_names": ["-h", "--help"]}

app = typer.Typer(
    name="play",
    help="Datacenter CLI: Proxmox clusters, VMs, SLURM, unified identity (LDAP/Kerberos/VPN), email, and tool sync.",
    no_args_is_help=True,
    add_completion=False,
    context_settings=CONTEXT_SETTINGS,
)

# Register sub-applications from respective parsers
app.add_typer(cluster_app, name="cluster")
app.add_typer(vm_app, name="vm")
app.add_typer(slurm_app, name="slurm")
app.add_typer(user_app, name="user")
app.add_typer(auth_app, name="auth")
app.add_typer(vpn_app, name="vpn")
app.add_typer(tools_app, name="tools")
app.add_typer(notify_app, name="notify")


@app.callback()
def main_callback(ctx: typer.Context) -> None:
    """
    Main callback invoked before any command execution.
    Ensures CLUSTER_MASTER_KEY is available when running remote infrastructure commands.
    """
    import sys
    import os

    # Do not prompt if user is simply asking for help or running local-only commands
    if ctx.invoked_subcommand is None:
        return
    if ctx.invoked_subcommand in ("notify", "check"):
        return
    if ctx.invoked_subcommand == "tools" and len(sys.argv) >= 3 and sys.argv[2] == "list":
        return
    for arg in sys.argv:
        if arg in ["-h", "--help"]:
            return

    # Check and prompt if missing
    if not os.environ.get("CLUSTER_MASTER_KEY"):
        if sys.stdin.isatty():
            prompt_key = typer.prompt("Enter CLUSTER_MASTER_KEY", hide_input=True)
            if prompt_key:
                os.environ["CLUSTER_MASTER_KEY"] = prompt_key


# ---------------------------------------------------------------------------
# Global Root Commands: status and check
# ---------------------------------------------------------------------------

@app.command("status", help="Display overview of cluster nodes, storages, and virtual machines.")
def cluster_status(
    live: bool = typer.Option(
        False,
        "-l",
        "--live",
        help="Query real-time metrics (status, CPU %, RAM used, uptime) directly from Proxmox REST API.",
    ),
) -> None:
    config = get_cluster_config()
    clusters = config.get("cluster", {})
    storages = config.get("storage", {})
    vms = config.get("vm", {})

    console.print("[bold cyan]=== Caloba Datacenter Infrastructure Overview ===[/bold cyan]\n")

    # 1. Proxmox Clusters Table
    if clusters:
        t_cluster = Table(title="Proxmox Clusters", show_header=True, header_style="bold magenta")
        t_cluster.add_column("Cluster Name", style="cyan bold")
        t_cluster.add_column("Domain", style="green")
        t_cluster.add_column("Master Node", style="yellow")
        t_cluster.add_column("Nodes Count", style="white")

        for cname, cinfo in clusters.items():
            nodes_count = len(cinfo.get("nodes", {}))
            t_cluster.add_row(
                cname,
                cinfo.get("domain", "N/A"),
                cinfo.get("master", "N/A"),
                str(nodes_count),
            )
        console.print(t_cluster)
        console.print("")

    # 2. Storages Table
    if storages:
        t_storage = Table(title="Cluster Storage Pools", show_header=True, header_style="bold yellow")
        t_storage.add_column("Storage ID", style="cyan bold")
        t_storage.add_column("Type", style="yellow")
        t_storage.add_column("Server IP", style="green")
        t_storage.add_column("Export Path", style="white")

        for s in parse_all_storages(config):
            t_storage.add_row(s.name, "NFS", s.server, s.path)
        console.print(t_storage)
        console.print("")

    # 3. VMs Table (Static or Live)
    if vms:
        if live:
            from concurrent.futures import ThreadPoolExecutor

            t_vms = Table(title="Virtual Machines & Worknodes (Live Proxmox API)", show_header=True, header_style="bold blue")
            t_vms.add_column("VM Name", style="cyan bold")
            t_vms.add_column("VMID", style="yellow")
            t_vms.add_column("Assigned IP", style="green")
            t_vms.add_column("Status", style="bold")
            t_vms.add_column("CPU (%)", style="white")
            t_vms.add_column("RAM Used", style="white")
            t_vms.add_column("RAM Max", style="white")
            t_vms.add_column("Uptime", style="magenta")

            def fetch_metrics(vname: str):
                vm_obj = VM(vname)
                m = vm_obj.get_live_status()
                return vname, m

            with ThreadPoolExecutor(max_workers=8) as executor:
                results = dict(executor.map(fetch_metrics, vms.keys()))

            for vname, vprop in vms.items():
                metrics = results.get(vname, {})
                status_raw = metrics.get("status", "UNKNOWN")
                status_colored = f"[bold green]{status_raw}[/bold green]" if status_raw == "RUNNING" else f"[bold red]{status_raw}[/bold red]"
                cpu_str = f"{metrics.get('cpu', 0.0)}%"
                ram_used_str = f"{metrics.get('memory_used_mb', 0):,} MB"
                ram_max_str = f"{metrics.get('memory_max_mb', 0):,} MB"

                uptime_s = metrics.get("uptime", 0)
                if uptime_s > 86400:
                    uptime_str = f"{uptime_s // 86400}d {(uptime_s % 86400) // 3600}h"
                elif uptime_s > 3600:
                    uptime_str = f"{uptime_s // 3600}h {(uptime_s % 3600) // 60}m"
                else:
                    uptime_str = f"{uptime_s}s"

                t_vms.add_row(
                    vname,
                    str(vprop.get("vmid", "N/A")),
                    vprop.get("ip_address", "N/A"),
                    status_colored,
                    cpu_str,
                    ram_used_str,
                    ram_max_str,
                    uptime_str,
                )
            console.print(t_vms)
        else:
            t_vms = Table(title="Virtual Machines & Worknodes", show_header=True, header_style="bold blue")
            t_vms.add_column("VM Name", style="cyan bold")
            t_vms.add_column("VMID", style="yellow")
            t_vms.add_column("Assigned IP", style="green")
            t_vms.add_column("Cluster", style="magenta")
            t_vms.add_column("Cores", style="white")
            t_vms.add_column("RAM (MB)", style="white")

            for vname, vprop in vms.items():
                t_vms.add_row(
                    vname,
                    str(vprop.get("vmid", "N/A")),
                    vprop.get("ip_address", "N/A"),
                    vprop.get("cluster", "N/A"),
                    str(vprop.get("cores", "N/A")),
                    str(vprop.get("memory", "N/A")),
                )
            console.print(t_vms)


@app.command("check", help="Verify integrity of cluster configuration and Ansible inventory.")
def check_config() -> None:
    console.print("[bold blue]Checking Datacenter configuration integrity...[/bold blue]")
    ok = True

    try:
        cfg = get_cluster_config()
        clusters = cfg.get("cluster", {})
        console.print(f"[green]✔ cluster.json loaded successfully ({len(clusters)} cluster(s) defined).[/green]")
    except Exception as e:
        console.print(f"[bold red]✘ Failed to read cluster.json: {e}[/bold red]")
        ok = False

    hpath = get_host_path()
    import os
    if os.path.exists(hpath):
        console.print(f"[green]✔ Ansible hosts inventory found at {hpath}.[/green]")
    else:
        console.print(f"[bold red]✘ Ansible hosts file missing at {hpath}.[/bold red]")
        ok = False

    if not ok:
        raise typer.Exit(code=1)
    console.print("[bold green]All configuration integrity checks passed![/bold green]")


def run() -> None:
    """CLI entry point executed by 'play' console script."""
    app()


if __name__ == "__main__":
    app()
