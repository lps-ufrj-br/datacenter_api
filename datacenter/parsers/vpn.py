from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import typer
from rich.console import Console
from rich.table import Table

from datacenter.identity.manager import VpnManager
from datacenter.notify.mailer import EmailNotifier, SmtpConfig

console = Console()
err_console = Console(stderr=True)

vpn_app = typer.Typer(
    name="vpn",
    help="Manage OpenVPN clients, LDAP sync, and container service on vpn-server.",
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)


def _dump_json(obj) -> str:
    if isinstance(obj, list):
        return json.dumps([i.model_dump(mode="json") if hasattr(i, "model_dump") else i.dict() for i in obj], indent=2)
    if hasattr(obj, "model_dump"):
        return json.dumps(obj.model_dump(mode="json"), indent=2)
    return json.dumps(obj, indent=2)


@vpn_app.command("list", help="List OpenVPN client certificates on vpn-server.")
def vpn_list(
    status: Optional[str] = typer.Option(None, "--status", help="Filter by status (VALID, REVOKED, EXPIRED)."),
    as_json: bool = typer.Option(False, "--json", help="Output as JSON."),
) -> None:
    try:
        clients = VpnManager().list_clients(status=status)
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    if as_json:
        print(_dump_json(clients))
        return

    table = Table(title="OpenVPN Clients (vpn-server)")
    table.add_column("Client", style="cyan bold", no_wrap=True)
    table.add_column("Valid From", style="white")
    table.add_column("Valid Until", style="white")
    table.add_column("Status", style="bold")
    styles = {"VALID": "[green]VALID[/green]", "REVOKED": "[red]REVOKED[/red]", "EXPIRED": "[yellow]EXPIRED[/yellow]"}
    for c in clients:
        table.add_row(c.name, c.begin, c.end, styles.get(c.status.upper(), c.status))
    console.print(table)


@vpn_app.command("create", help="Create an OpenVPN profile on vpn-server and download <username>.ovpn locally.")
def vpn_create(
    username: str = typer.Argument(..., help="Client username."),
    password: Optional[str] = typer.Option(None, "-p", "--password", help="Explicit client key password (random if omitted)."),
    password_length: int = typer.Option(16, "--password-length", help="Random password length (default 16)."),
    nopass: bool = typer.Option(False, "--nopass", help="Create client without key password."),
    ca_password: Optional[str] = typer.Option(None, "--ca-password", help="OpenVPN CA passphrase (or OPENVPN_CA_PASS)."),
    output_dir: Path = typer.Option(Path("./ovpn-out"), "-d", "--output-dir", help="Local directory to save <username>.ovpn."),
    send_email: bool = typer.Option(False, "--send-email", help="Send .ovpn and password via SMTP (cluster@lps.ufrj.br)."),
    to: Optional[str] = typer.Option(None, "--to", help="Recipient email address (required with --send-email)."),
    full_name: Optional[str] = typer.Option(None, "--full-name", help="Recipient full name for email greeting."),
    split_email: bool = typer.Option(False, "--split-email", help="Send .ovpn and password in two separate emails."),
    email_preview: bool = typer.Option(False, "--email-preview", help="Save .eml preview locally without sending."),
    as_json: bool = typer.Option(False, "--json", help="Output result as JSON."),
) -> None:
    if (send_email or email_preview) and not to:
        err_console.print("[bold red]Error:[/bold red] --to is required when using --send-email or --email-preview.")
        raise typer.Exit(code=1)

    try:
        res = VpnManager().create_client(
            username=username,
            output_dir=output_dir,
            password=password,
            random_password=(password is None and not nopass),
            password_length=password_length,
            nopass=nopass,
            ca_password=ca_password,
        )
        email_res = None
        if send_email or email_preview:
            notifier = EmailNotifier(config=SmtpConfig.from_env(prompt_password=(send_email and not email_preview)))
            email_res = notifier.send_vpn_only(
                username=res.username,
                full_name=full_name or res.username,
                to_addr=to or "",
                ovpn_path=Path(res.ovpn_local_path),
                vpn_password=res.vpn_password,
                split_email=split_email,
                preview_dir=output_dir if email_preview else None,
            )
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    if as_json:
        payload = res.model_dump(mode="json") if hasattr(res, "model_dump") else res.dict()
        if email_res:
            payload["email"] = email_res.model_dump(mode="json") if hasattr(email_res, "model_dump") else email_res.dict()
        print(json.dumps(payload, indent=2))
    else:
        console.print(f"[bold green]✔[/bold green] Created OpenVPN client [cyan]{res.username}[/cyan]")
        console.print(f"  Local OVPN   : [cyan]{res.ovpn_local_path}[/cyan] (chmod 600)")
        console.print(f"  VPN Password : [bold yellow]{res.vpn_password or '(nopass)'}[/bold yellow]")
        if email_res:
            if email_res.sent:
                console.print(f"  Email        : [bold green]SENT[/bold green] -> {email_res.recipient}")
            elif email_res.preview_files:
                console.print(f"  Email Preview: {', '.join(email_res.preview_files)}")


@vpn_app.command("get", help="Download an existing client's .ovpn file from vpn-server.")
def vpn_get(
    username: str = typer.Argument(..., help="Existing client name."),
    output: Optional[Path] = typer.Option(None, "-o", "--output", help="Local .ovpn destination path."),
) -> None:
    dest = output if output is not None else Path(f"./{username}.ovpn")
    try:
        saved = VpnManager().get_client(username, dest)
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)
    console.print(f"[bold green]✔[/bold green] Downloaded [cyan]{saved}[/cyan] (chmod 600)")


@vpn_app.command("revoke", help="Revoke an OpenVPN client certificate on vpn-server.")
def vpn_revoke(
    username: str = typer.Argument(..., help="Client name to revoke."),
    remove: bool = typer.Option(True, "--remove/--keep-files", help="Remove crt/key/req files after revoking."),
    ca_password: Optional[str] = typer.Option(None, "--ca-password", help="OpenVPN CA passphrase."),
    force: bool = typer.Option(False, "-f", "--force", help="Skip confirmation prompt."),
) -> None:
    if not force:
        if not typer.confirm(f"Revoke OpenVPN client '{username}' (remove={remove})?"):
            console.print("[yellow]Aborted.[/yellow]")
            raise typer.Exit(code=0)
    try:
        VpnManager().revoke_client(username, remove=remove, ca_password=ca_password)
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)
    console.print(f"[bold green]✔[/bold green] Revoked OpenVPN client [cyan]{username}[/cyan].")


@vpn_app.command("sync-ldap", help="Run vpn-user sync-ldap on vpn-server and download all generated .ovpn + credentials locally.")
def vpn_sync_ldap(
    output_dir: Optional[Path] = typer.Option(None, "-d", "--output-dir", help="Local directory to store downloaded .ovpn and credentials."),
    group: Optional[str] = typer.Option(None, "--group", help="Filter LDAP users by POSIX group (e.g., lps)."),
    exclude: Optional[List[str]] = typer.Option(None, "--exclude", help="Usernames to skip."),
    only: Optional[List[str]] = typer.Option(None, "--only", help="Only process these usernames."),
    recreate_revoked: bool = typer.Option(False, "--recreate-revoked", help="Recreate certs for REVOKED users."),
    password_length: int = typer.Option(16, "--password-length", help="Random password length."),
    nopass: bool = typer.Option(False, "--nopass", help="Create clients without password."),
    ca_password: Optional[str] = typer.Option(None, "--ca-password", help="OpenVPN CA passphrase."),
    send_email: bool = typer.Option(False, "--send-email", help="Email each newly created user (requires mail attribute in LDAP)."),
    split_email: bool = typer.Option(False, "--split-email", help="Send .ovpn and password in separate emails."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview users to create without generating certs."),
) -> None:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = output_dir if output_dir is not None else Path(f"./ovpn-sync-{stamp}")
    try:
        summary = VpnManager().sync_ldap(
            output_dir=out_dir,
            group=group,
            exclude=exclude,
            only=only,
            recreate_revoked=recreate_revoked,
            password_length=password_length,
            nopass=nopass,
            ca_password=ca_password,
            dry_run=dry_run,
        )
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    if dry_run:
        table = Table(title="OpenVPN LDAP Sync — Dry-Run Preview")
        table.add_column("Username", style="cyan bold", no_wrap=True)
        table.add_column("Full Name", style="white")
        table.add_column("Status", style="bold", no_wrap=True)
        table.add_column("Password", style="yellow")
        table.add_column("Target Local OVPN", style="dim", overflow="fold")
        for e in summary.entries:
            table.add_row(
                str(e.get("username", "")),
                str(e.get("full_name", "") or "-"),
                str(e.get("status", "")),
                str(e.get("password", "") or "-"),
                str(e.get("ovpn_file", "") or "-"),
            )
        console.print(table)
        console.print(
            f"[bold blue]Dry-run summary:[/bold blue] {summary.created_count} would be created, "
            f"{summary.skipped_count} skipped."
        )
        return

    table = Table(title="Remote OpenVPN LDAP Sync (Downloaded Locally)")
    table.add_column("Username", style="cyan bold", no_wrap=True)
    table.add_column("Full Name", style="white")
    table.add_column("Status", style="bold", no_wrap=True)
    table.add_column("Password", style="yellow", overflow="fold")
    table.add_column("Local OVPN", style="dim", overflow="fold")
    for e in summary.entries:
        table.add_row(
            str(e.get("username", "")),
            str(e.get("full_name", "") or "-"),
            str(e.get("status", "")),
            str(e.get("password", "") or "-"),
            str(e.get("ovpn_file", "") or "-"),
        )
    console.print(table)
    console.print(
        f"[bold]Summary:[/bold] [green]{summary.created_count} created[/green] | "
        f"[yellow]{summary.skipped_count} skipped[/yellow] | [red]{summary.failed_count} failed[/red]"
    )
    if summary.csv_path:
        console.print(f"[bold blue]Credentials CSV  (chmod 600):[/bold blue] {summary.csv_path}")
    if summary.json_path:
        console.print(f"[bold blue]Credentials JSON (chmod 600):[/bold blue] {summary.json_path}")

    if send_email:
        created_with_mail = [
            e for e in summary.entries if e.get("status") == "CREATED" and e.get("mail") and e.get("ovpn_file")
        ]
        created_no_mail = [
            e["username"] for e in summary.entries if e.get("status") == "CREATED" and not e.get("mail")
        ]
        if created_no_mail:
            console.print(f"[yellow]Skipped email (no LDAP mail attribute):[/yellow] {', '.join(created_no_mail)}")
        if created_with_mail:
            if typer.confirm(f"Send VPN credential emails to {len(created_with_mail)} user(s)?"):
                notifier = EmailNotifier(config=SmtpConfig.from_env(prompt_password=True))
                for e in created_with_mail:
                    notifier.send_vpn_only(
                        username=e["username"],
                        full_name=e.get("full_name") or e["username"],
                        to_addr=e["mail"],
                        ovpn_path=Path(e["ovpn_file"]),
                        vpn_password=e.get("password"),
                        split_email=split_email,
                    )
                    console.print(f"[green]✉ Sent[/green] -> {e['username']} ({e['mail']})")


@vpn_app.command("backup", help="Trigger `vpn-backup dump` on vpn-server.")
def vpn_backup() -> None:
    try:
        out = VpnManager().backup()
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)
    console.print(out)


@vpn_app.command("status", help="Show OpenVPN Docker container status on vpn-server.")
def vpn_status() -> None:
    try:
        console.print(VpnManager().service_action("status"))
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)


@vpn_app.command("restart", help="Restart OpenVPN Docker container on vpn-server.")
def vpn_restart() -> None:
    try:
        console.print(VpnManager().service_action("restart"))
        console.print("[bold green]✔[/bold green] OpenVPN container restarted.")
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)


@vpn_app.command("logs", help="Show recent OpenVPN Docker container logs on vpn-server.")
def vpn_logs() -> None:
    try:
        console.print(VpnManager().service_action("logs"))
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)
