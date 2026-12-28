from __future__ import annotations

import json
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from datacenter.tools.manager import ToolsSyncManager

console = Console()
err_console = Console(stderr=True)

tools_app = typer.Typer(
    name="tools",
    help="Inspect, sync (`make setup-tools`), and roll out (`make update`) infrastructure repos across cluster hosts.",
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)


def _render_sync_results(rows, *, title: str, target_col_label: str, as_json: bool) -> None:
    if as_json:
        payload = [r.model_dump(mode="json") if hasattr(r, "model_dump") else r.dict() for r in rows]
        print(json.dumps(payload, indent=2))
    else:
        table = Table(title=title, show_lines=False)
        table.add_column("Host", style="cyan bold", no_wrap=True)
        table.add_column("Component", style="magenta")
        table.add_column("Repo Path", style="white")
        table.add_column("Commit", style="yellow")
        table.add_column(target_col_label, style="bold")
        table.add_column("Status", style="bold")
        has_err = any(r.error for r in rows)
        if has_err:
            table.add_column("Error", style="red", overflow="fold")

        st_style = {
            "UPDATED": "[bold green]UPDATED[/bold green]",
            "CLONED": "[bold green]CLONED[/bold green]",
            "UP2DATE": "[green]UP2DATE[/green]",
            "WOULD_SYNC": "[bold blue]WOULD_SYNC[/bold blue]",
            "WOULD_CLONE_AND_SYNC": "[bold blue]WOULD_CLONE[/bold blue]",
            "DIRTY_SKIPPED": "[bold yellow]DIRTY_SKIPPED[/bold yellow]",
            "MAKE_FAILED": "[bold red]MAKE_FAILED[/bold red]",
            "FAILED": "[bold red]FAILED[/bold red]",
            "UNREACHABLE": "[bold red]UNREACHABLE[/bold red]",
        }
        for r in rows:
            if r.commit_before and r.commit_after:
                commit_col = f"{r.commit_before} → {r.commit_after}"
            else:
                commit_col = r.commit_after or r.commit_before or "-"
            make_col = "[green]OK[/green]" if r.setup_tools_ok else ("[red]FAIL[/red]" if r.setup_tools_ran else "-")
            row = [
                r.host,
                r.component,
                r.repo_path or "-",
                commit_col,
                make_col,
                st_style.get(r.status, r.status),
            ]
            if has_err:
                row.append(r.error or "")
            table.add_row(*row)
        console.print(table)

    bad_states = {"FAILED", "MAKE_FAILED", "ERROR", "UNREACHABLE", "PARSE_ERROR", "NO_HOSTS"}
    if any(r.status in bad_states for r in rows):
        raise typer.Exit(code=1)


@tools_app.command("list", help="List configured infrastructure repositories from data/tools_repos.yaml.")
def tools_list(
    as_json: bool = typer.Option(False, "--json", help="Output catalog as JSON."),
) -> None:
    mgr = ToolsSyncManager()
    catalog = mgr.list_components()
    if as_json:
        print(json.dumps(catalog.model_dump(mode="json") if hasattr(catalog, "model_dump") else catalog.dict(), indent=2))
        return

    table = Table(title="Configured Infrastructure Tool Repositories", show_lines=False)
    table.add_column("Component", style="cyan bold", no_wrap=True)
    table.add_column("Ansible Group", style="yellow")
    table.add_column("Branch", style="green")
    table.add_column("Sync Target", style="magenta")
    table.add_column("Update Target", style="blue")
    table.add_column("Search Paths", style="white")

    for name, spec in catalog.components.items():
        table.add_row(
            name,
            spec.hosts,
            spec.branch,
            spec.make_target,
            spec.update_target or "-",
            ", ".join(spec.search_paths),
        )
    console.print(table)


@tools_app.command("status", help="Inspect Git commit and working tree status of remote tool repos (read-only).")
def tools_status(
    component: Optional[str] = typer.Argument(None, help="Component name (omit to check all components)."),
    hosts: Optional[str] = typer.Option(None, "--hosts", help="Override target Ansible hosts/group."),
    path: Optional[str] = typer.Option(None, "--path", help="Force explicit remote repo path."),
    branch: Optional[str] = typer.Option(None, "--branch", help="Override Git branch."),
    as_json: bool = typer.Option(False, "--json", help="Output status as JSON."),
) -> None:
    mgr = ToolsSyncManager()
    try:
        rows = mgr.check_status(
            component=component,
            hosts_override=hosts,
            path_override=path,
            branch_override=branch,
        )
    except ValueError as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    if as_json:
        payload = [r.model_dump(mode="json") if hasattr(r, "model_dump") else r.dict() for r in rows]
        print(json.dumps(payload, indent=2))
        return

    table = Table(title="Remote Tool Repositories Status", show_lines=False)
    table.add_column("Host", style="cyan bold", no_wrap=True)
    table.add_column("Component", style="magenta")
    table.add_column("Repo Path", style="white")
    table.add_column("Local", style="yellow")
    table.add_column("Origin", style="blue")
    table.add_column("Status", style="bold")
    if any(r.error for r in rows):
        table.add_column("Error", style="red", overflow="fold")

    st_style = {
        "UP2DATE": "[bold green]UP2DATE[/bold green]",
        "BEHIND": "[bold yellow]BEHIND[/bold yellow]",
        "DIRTY": "[bold red]DIRTY[/bold red]",
        "MISSING": "[dim]MISSING[/dim]",
        "UNREACHABLE": "[bold red]UNREACHABLE[/bold red]",
    }
    has_err = any(r.error for r in rows)
    for r in rows:
        row = [
            r.host,
            r.component,
            r.repo_path or "-",
            r.local_commit or "-",
            r.remote_commit or "-",
            st_style.get(r.status, r.status),
        ]
        if has_err:
            row.append(r.error or "")
        table.add_row(*row)
    console.print(table)


@tools_app.command("sync", help="Git pull remote repo(s) and execute `make setup-tools` across target hosts.")
def tools_sync(
    component: Optional[str] = typer.Argument(None, help="Component name (e.g., worknode, openvpn, authenticator, or 'all')."),
    sync_all: bool = typer.Option(False, "--all", help="Sync all components configured in data/tools_repos.yaml."),
    hosts: Optional[str] = typer.Option(None, "--hosts", help="Override target hosts (e.g., caloba10,caloba11)."),
    path: Optional[str] = typer.Option(None, "--path", help="Force explicit remote repository path."),
    branch: Optional[str] = typer.Option(None, "--branch", help="Override Git branch."),
    clone_if_missing: bool = typer.Option(True, "--clone-if-missing/--no-clone-if-missing", help="Clone repo into default_path if missing."),
    reset: bool = typer.Option(False, "--reset", help="Discard local changes with `git reset --hard origin/<branch>`."),
    only_if_changed: bool = typer.Option(False, "--only-if-changed", help="Run `make setup-tools` only when commit changed."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview sync without modifying remote repos."),
    as_json: bool = typer.Option(False, "--json", help="Output sync results as JSON."),
) -> None:
    mgr = ToolsSyncManager()
    try:
        rows = mgr.sync(
            component=component,
            sync_all=sync_all,
            hosts_override=hosts,
            path_override=path,
            branch_override=branch,
            clone_if_missing=clone_if_missing,
            reset=reset,
            only_if_changed=only_if_changed,
            dry_run=dry_run,
        )
    except ValueError as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    _render_sync_results(
        rows,
        title="Remote Tools Sync Results",
        target_col_label="setup-tools",
        as_json=as_json,
    )


@tools_app.command(
    "update",
    help="Git pull and run `make update` across supported cluster nodes (slurmcontrol, worknode, hostnode).",
)
def tools_update(
    component: Optional[str] = typer.Argument(None, help="Component name: slurmcontrol, worknode, hostnode, or 'all'."),
    update_all: bool = typer.Option(False, "--all", help="Update all supported components (slurmcontrol, worknode, hostnode)."),
    hosts: Optional[str] = typer.Option(None, "--hosts", help="Override target hosts (e.g., caloba10 or caloba-v01)."),
    path: Optional[str] = typer.Option(None, "--path", help="Force explicit remote repository path."),
    branch: Optional[str] = typer.Option(None, "--branch", help="Override Git branch."),
    clone_if_missing: bool = typer.Option(True, "--clone-if-missing/--no-clone-if-missing", help="Clone repo into default_path if missing."),
    reset: bool = typer.Option(False, "--reset", help="Discard local changes with `git reset --hard origin/<branch>`."),
    only_if_changed: bool = typer.Option(False, "--only-if-changed", help="Run `make update` only when commit changed."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview update without modifying remote repos."),
    as_json: bool = typer.Option(False, "--json", help="Output update results as JSON."),
) -> None:
    mgr = ToolsSyncManager()
    try:
        rows = mgr.update(
            component=component,
            update_all=update_all,
            hosts_override=hosts,
            path_override=path,
            branch_override=branch,
            clone_if_missing=clone_if_missing,
            reset=reset,
            only_if_changed=only_if_changed,
            dry_run=dry_run,
        )
    except ValueError as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    _render_sync_results(
        rows,
        title="Remote Production Update Results (`make update`)",
        target_col_label="make update",
        as_json=as_json,
    )
