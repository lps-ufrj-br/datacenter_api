from __future__ import annotations

import json
from typing import List, Optional

import typer
from rich.console import Console
from rich.table import Table

from datacenter.identity.manager import AuthManager

console = Console()
err_console = Console(stderr=True)

auth_app = typer.Typer(
    name="auth",
    help="Manage OpenLDAP and Kerberos accounts directly on auth-server.",
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)


def _dump_json(obj) -> str:
    if isinstance(obj, list):
        return json.dumps([i.model_dump(mode="json") if hasattr(i, "model_dump") else i.dict() for i in obj], indent=2)
    if hasattr(obj, "model_dump"):
        return json.dumps(obj.model_dump(mode="json"), indent=2)
    return json.dumps(obj, indent=2)


@auth_app.command("list", help="List OpenLDAP + Kerberos accounts on auth-server.")
def auth_list(
    fast: bool = typer.Option(False, "--fast", help="Skip per-user Kerberos lock checks."),
    as_json: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    try:
        users = AuthManager().list_users(fast=fast)
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    if as_json:
        print(_dump_json(users))
        return

    table = Table(title="Auth-Server Accounts (OpenLDAP + Kerberos)")
    table.add_column("Username", style="cyan bold", no_wrap=True)
    table.add_column("Full Name", style="white")
    table.add_column("UID", justify="right", style="dim")
    table.add_column("Groups", style="magenta")
    table.add_column("LDAP", style="bold")
    table.add_column("Kerberos", style="bold")
    table.add_column("Email", style="dim")

    for u in users:
        ldap_st = "[green]OK[/green]" if u.in_ldap else "[red]MISSING[/red]"
        krb_st = "[red]MISSING[/red]" if not u.in_kerberos else ("[yellow]LOCKED[/yellow]" if u.kerberos_locked else "[green]ACTIVE[/green]")
        table.add_row(u.uid, u.cn or "-", str(u.uid_number or "-"), ",".join(u.groups) or "-", ldap_st, krb_st, u.mail or "-")
    console.print(table)


@auth_app.command("groups", help="List POSIX groups from OpenLDAP on auth-server.")
def auth_groups(
    as_json: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    try:
        groups = AuthManager().list_groups()
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    if as_json:
        print(_dump_json(groups))
        return

    table = Table(title="OpenLDAP POSIX Groups")
    table.add_column("Group", style="cyan bold")
    table.add_column("GID", style="yellow", justify="right")
    table.add_column("Members", style="white")
    for g in groups:
        table.add_row(g.cn, str(g.gid_number or "-"), ", ".join(g.members) or "-")
    console.print(table)


@auth_app.command("create", help="Create a user in OpenLDAP and Kerberos on auth-server.")
def auth_create(
    username: str = typer.Argument(..., help="Username in lowercase 'first.last' format."),
    first_name: Optional[str] = typer.Option(None, "--first-name", help="First name (givenName)."),
    last_name: Optional[str] = typer.Option(None, "--last-name", help="Last name (sn)."),
    mail: Optional[str] = typer.Option(None, "--mail", help="Email address."),
    group: str = typer.Option("lps", "--group", help="Primary POSIX group."),
    extra_group: Optional[List[str]] = typer.Option(None, "--extra-group", help="Additional POSIX groups."),
    shell: str = typer.Option("/bin/bash", "--shell", help="Login shell."),
    password: Optional[str] = typer.Option(None, "--password", help="Initial password (random if omitted)."),
    need_change: bool = typer.Option(True, "--need-change/--no-need-change", help="Force password change on first login."),
    kerberos_only: bool = typer.Option(False, "--kerberos-only", help="Create Kerberos principal only."),
    ldap_only: bool = typer.Option(False, "--ldap-only", help="Create OpenLDAP entry only."),
    as_json: bool = typer.Option(False, "--json", help="Output result as JSON."),
) -> None:
    try:
        res = AuthManager().create_user(
            username=username,
            first_name=first_name,
            last_name=last_name,
            mail=mail,
            group=group,
            extra_groups=extra_group,
            shell=shell,
            password=password,
            need_change=need_change,
            kerberos_only=kerberos_only,
            ldap_only=ldap_only,
        )
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    if as_json:
        print(_dump_json(res))
    else:
        console.print(f"[bold green]✔[/bold green] Created [cyan]{res.get('uid')}[/cyan] (UID={res.get('uid_number')})")
        console.print(f"  Temp Password: [bold yellow]{res.get('temporary_password')}[/bold yellow]")


@auth_app.command("update", help="Update LDAP attributes or groups for an existing user.")
def auth_update(
    username: str = typer.Argument(..., help="Username (uid)."),
    first_name: Optional[str] = typer.Option(None, "--first-name", help="New first name."),
    last_name: Optional[str] = typer.Option(None, "--last-name", help="New last name."),
    mail: Optional[str] = typer.Option(None, "--mail", help="New email address."),
    shell: Optional[str] = typer.Option(None, "--shell", help="New login shell."),
    add_group: Optional[List[str]] = typer.Option(None, "--add-group", help="Add to POSIX group(s)."),
    remove_group: Optional[List[str]] = typer.Option(None, "--remove-group", help="Remove from POSIX group(s)."),
    as_json: bool = typer.Option(False, "--json", help="Output result as JSON."),
) -> None:
    try:
        res = AuthManager().update_user(
            username=username,
            first_name=first_name,
            last_name=last_name,
            mail=mail,
            shell=shell,
            add_groups=add_group,
            remove_groups=remove_group,
        )
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    if as_json:
        print(_dump_json(res))
    else:
        console.print(f"[bold green]✔[/bold green] Updated [cyan]{username}[/cyan]: {res.get('details')}")


@auth_app.command("reset-password", help="Reset Kerberos password for a user on auth-server.")
def auth_reset_password(
    username: str = typer.Argument(..., help="Username."),
    password: Optional[str] = typer.Option(None, "-p", "--password", help="New password (random if omitted)."),
    need_change: bool = typer.Option(True, "--need-change/--no-need-change", help="Force password change on next login."),
    as_json: bool = typer.Option(False, "--json", help="Output result as JSON."),
) -> None:
    try:
        res = AuthManager().reset_password(username=username, password=password, need_change=need_change)
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    if as_json:
        print(_dump_json(res))
    else:
        pw = res.get("details", {}).get("temporary_password")
        console.print(f"[bold green]✔[/bold green] Password reset for [cyan]{username}[/cyan]: [bold yellow]{pw}[/bold yellow]")


@auth_app.command("lock", help="Lock a user's Kerberos principal (-allow_tix).")
def auth_lock(
    username: str = typer.Argument(..., help="Username."),
    as_json: bool = typer.Option(False, "--json", help="Output result as JSON."),
) -> None:
    try:
        res = AuthManager().lock_user(username)
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)
    if as_json:
        print(_dump_json(res))
    else:
        console.print(f"[bold yellow]🔒[/bold yellow] Locked [cyan]{username}[/cyan].")


@auth_app.command("unlock", help="Unlock a user's Kerberos principal (+allow_tix).")
def auth_unlock(
    username: str = typer.Argument(..., help="Username."),
    as_json: bool = typer.Option(False, "--json", help="Output result as JSON."),
) -> None:
    try:
        res = AuthManager().unlock_user(username)
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)
    if as_json:
        print(_dump_json(res))
    else:
        console.print(f"[bold green]🔓[/bold green] Unlocked [cyan]{username}[/cyan].")


@auth_app.command("delete", help="Permanently delete a user from Kerberos and/or OpenLDAP.")
def auth_delete(
    username: str = typer.Argument(..., help="Username."),
    keep_ldap: bool = typer.Option(False, "--keep-ldap", help="Keep LDAP entry."),
    keep_krb: bool = typer.Option(False, "--keep-krb", help="Keep Kerberos principal."),
    force: bool = typer.Option(False, "-f", "--force", help="Skip confirmation prompt."),
    as_json: bool = typer.Option(False, "--json", help="Output result as JSON."),
) -> None:
    if not force:
        if not typer.confirm(f"Permanently delete '{username}' from auth-server?"):
            console.print("[yellow]Aborted.[/yellow]")
            raise typer.Exit(code=0)
    try:
        res = AuthManager().delete_user(username, keep_ldap=keep_ldap, keep_krb=keep_krb)
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)
    if as_json:
        print(_dump_json(res))
    else:
        console.print(f"[bold green]✔[/bold green] Deleted [cyan]{username}[/cyan]: {res.get('details')}")


@auth_app.command("backup", help="Trigger `auth-backup dump` on auth-server.")
def auth_backup() -> None:
    try:
        out = AuthManager().backup()
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)
    console.print(out)
