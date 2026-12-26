from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional

import typer
from rich.console import Console
from rich.table import Table

from datacenter.identity.manager import UserOrchestrator
from datacenter.notify.mailer import EmailNotifier, SmtpConfig

console = Console()
err_console = Console(stderr=True)

user_app = typer.Typer(
    name="user",
    help="Unified cluster user lifecycle across OpenLDAP, Kerberos, OpenVPN, and SMTP email.",
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)


def _dump_json(obj) -> str:
    if isinstance(obj, list):
        return json.dumps([i.model_dump(mode="json") if hasattr(i, "model_dump") else i.dict() for i in obj], indent=2)
    if hasattr(obj, "model_dump"):
        return json.dumps(obj.model_dump(mode="json"), indent=2)
    return json.dumps(obj, indent=2)


@user_app.command("list", help="360-degree view of cluster users across LDAP, Kerberos, and OpenVPN.")
def user_list(
    only_active: bool = typer.Option(False, "--only-active", help="Show only active (non-locked) LDAP+Kerberos users."),
    only_locked: bool = typer.Option(False, "--only-locked", help="Show only locked Kerberos users."),
    without_vpn: bool = typer.Option(False, "--without-vpn", help="Show only users without a VALID OpenVPN certificate."),
    fast: bool = typer.Option(False, "--fast", help="Skip per-user Kerberos lock check for faster queries."),
    as_json: bool = typer.Option(False, "--json", help="Output as JSON."),
    output: Optional[Path] = typer.Option(None, "-o", "--output", help="Save JSON output to file."),
) -> None:
    try:
        users = UserOrchestrator().list_users_360(fast=fast)
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    if only_active:
        users = [u for u in users if u.in_ldap and u.in_kerberos and not u.kerberos_locked]
    if only_locked:
        users = [u for u in users if u.kerberos_locked]
    if without_vpn:
        users = [u for u in users if u.vpn_status != "VALID"]

    if as_json or output is not None:
        rendered = _dump_json(users)
        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered + "\n", encoding="utf-8")
            console.print(f"[bold green]✔[/bold green] Saved {len(users)} user(s) to [cyan]{output}[/cyan]")
        else:
            print(rendered)
        return

    table = Table(title="LPS Cluster Users — 360° Overview (LDAP + Kerberos + OpenVPN)")
    table.add_column("Username", style="cyan bold", no_wrap=True)
    table.add_column("Full Name", style="white")
    table.add_column("UID", justify="right", style="dim")
    table.add_column("LDAP", style="bold")
    table.add_column("Kerberos", style="bold")
    table.add_column("OpenVPN", style="bold")
    table.add_column("Email", style="dim")

    vpn_styles = {
        "VALID": "[green]VALID[/green]",
        "REVOKED": "[red]REVOKED[/red]",
        "EXPIRED": "[yellow]EXPIRED[/yellow]",
        "NOT_CREATED": "[dim]NONE[/dim]",
    }
    for u in users:
        ldap_st = "[green]OK[/green]" if u.in_ldap else "[red]MISSING[/red]"
        krb_st = "[red]MISSING[/red]" if not u.in_kerberos else ("[yellow]LOCKED[/yellow]" if u.kerberos_locked else "[green]ACTIVE[/green]")
        table.add_row(
            u.username,
            u.full_name or "-",
            str(u.uid_number or "-"),
            ldap_st,
            krb_st,
            vpn_styles.get(u.vpn_status, u.vpn_status),
            u.mail or "-",
        )
    console.print(table)
    console.print(f"[dim]Total: {len(users)} user(s)[/dim]")


@user_app.command("create", help="Full user onboarding: OpenLDAP + Kerberos + OpenVPN + optional welcome email.")
def user_create(
    username: str = typer.Argument(..., help="Username in lowercase 'first.last' format (e.g., maria.silva)."),
    first_name: str = typer.Option(..., "--first-name", help="User first name (givenName)."),
    last_name: str = typer.Option(..., "--last-name", help="User last name (sn)."),
    mail: Optional[str] = typer.Option(None, "--mail", help="User email address (stored in LDAP & used by --send-email)."),
    group: str = typer.Option("lps", "--group", help="Primary POSIX group."),
    extra_group: Optional[List[str]] = typer.Option(None, "--extra-group", help="Additional POSIX groups."),
    shell: str = typer.Option("/bin/bash", "--shell", help="Login shell."),
    krb_password: Optional[str] = typer.Option(None, "--krb-password", help="Explicit initial Kerberos password (random if omitted)."),
    need_change: bool = typer.Option(True, "--need-change/--no-need-change", help="Force Kerberos password change on first login."),
    with_vpn: bool = typer.Option(True, "--with-vpn/--no-vpn", help="Create OpenVPN profile and download .ovpn locally."),
    vpn_password: Optional[str] = typer.Option(None, "--vpn-password", help="Explicit VPN key password (random if omitted)."),
    vpn_nopass: bool = typer.Option(False, "--vpn-nopass", help="Create VPN profile without key password."),
    vpn_password_length: int = typer.Option(16, "--vpn-password-length", help="Random VPN password length."),
    ca_password: Optional[str] = typer.Option(None, "--ca-password", help="OpenVPN CA passphrase (or OPENVPN_CA_PASS)."),
    output_dir: Optional[Path] = typer.Option(None, "-d", "--output-dir", help="Local directory for .ovpn and credentials (chmod 700/600)."),
    send_email: bool = typer.Option(False, "--send-email", help="Send welcome email with .ovpn, passwords & tutorial from cluster@lps.ufrj.br."),
    split_email: bool = typer.Option(False, "--split-email", help="Send passwords in a separate second email."),
    email_preview: bool = typer.Option(False, "--email-preview", help="Save .eml preview locally without sending via SMTP."),
    cc: Optional[str] = typer.Option(None, "--cc", help="Override CC email address."),
    as_json: bool = typer.Option(False, "--json", help="Print onboarding summary as JSON."),
) -> None:
    try:
        res = UserOrchestrator().onboard_user(
            username=username,
            first_name=first_name,
            last_name=last_name,
            mail=mail,
            group=group,
            extra_groups=extra_group,
            shell=shell,
            krb_password=krb_password,
            need_change=need_change,
            with_vpn=with_vpn,
            vpn_password=vpn_password,
            vpn_nopass=vpn_nopass,
            vpn_password_length=vpn_password_length,
            ca_password=ca_password,
            output_dir=output_dir,
            send_email=send_email,
            split_email=split_email,
            email_preview=email_preview,
            cc_addr=cc,
        )
    except Exception as exc:
        err_console.print(f"[bold red]Error during onboarding:[/bold red] {exc}")
        raise typer.Exit(code=1)

    if as_json:
        print(_dump_json(res))
        return

    table = Table(title=f"Onboarding Complete — {res.username}")
    table.add_column("Field", style="cyan bold")
    table.add_column("Value", style="white", overflow="fold")
    table.add_row("Username", res.username)
    table.add_row("Full Name", res.full_name)
    table.add_row("UID / GID", f"{res.uid_number} / {res.gid_number} ({res.primary_group})")
    table.add_row("Email", res.mail or "-")
    table.add_row("Kerberos Temp Password", f"[bold yellow]{res.kerberos_temp_password}[/bold yellow] (need_change={res.need_change})")
    if res.vpn_created:
        table.add_row("VPN Password", f"[bold yellow]{res.vpn_password or '(nopass)'}[/bold yellow]")
        table.add_row("Local OVPN File", f"[cyan]{res.ovpn_local_path}[/cyan] (chmod 600)")
    table.add_row("Credentials CSV / JSON", f"{res.credentials_csv}\n{res.credentials_json}")
    if res.email_result:
        if res.email_result.sent:
            table.add_row("Welcome Email", f"[bold green]SENT[/bold green] -> {res.email_result.recipient}")
        elif res.email_result.preview_files:
            table.add_row("Email Preview", "\n".join(res.email_result.preview_files))
    console.print(table)


@user_app.command("update", help="Update user attributes or POSIX groups in OpenLDAP.")
def user_update(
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
        res = UserOrchestrator().auth.update_user(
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


@user_app.command("reset-password", help="Reset Kerberos password (+needchange) and optionally notify user by email.")
def user_reset_password(
    username: str = typer.Argument(..., help="Username."),
    password: Optional[str] = typer.Option(None, "-p", "--password", help="Explicit new password (random if omitted)."),
    need_change: bool = typer.Option(True, "--need-change/--no-need-change", help="Force password change on next login."),
    send_email: bool = typer.Option(False, "--send-email", help="Send password reset email via cluster@lps.ufrj.br."),
    to: Optional[str] = typer.Option(None, "--to", help="Recipient email (auto-looked up from LDAP if omitted)."),
    email_preview: Optional[Path] = typer.Option(None, "--email-preview-dir", help="Save .eml preview locally."),
) -> None:
    orch = UserOrchestrator()
    try:
        res = orch.auth.reset_password(username=username, password=password, need_change=need_change)
        new_pw = res.get("details", {}).get("temporary_password", "")
        console.print(f"[bold green]✔[/bold green] Password reset for [cyan]{username}[/cyan]: [bold yellow]{new_pw}[/bold yellow]")

        if send_email or email_preview is not None:
            recipient = to
            full_name = username
            if not recipient:
                users = orch.auth.list_users(fast=True)
                match = next((u for u in users if u.uid == username), None)
                if match:
                    recipient = match.mail
                    full_name = match.cn or username
            if not recipient:
                raise RuntimeError(f"No email address found for '{username}'. Pass --to <email>.")
            notifier = EmailNotifier(config=SmtpConfig.from_env(prompt_password=(send_email and email_preview is None)))
            eres = notifier.send_password_reset(
                username=username,
                full_name=full_name,
                to_addr=recipient,
                krb_temp_password=new_pw,
                preview_dir=email_preview,
            )
            if eres.sent:
                console.print(f"[bold green]✉[/bold green] Reset notification sent to [cyan]{recipient}[/cyan].")
            elif eres.preview_files:
                console.print(f"[bold blue]Preview saved:[/bold blue] {', '.join(eres.preview_files)}")
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)


@user_app.command("revoke", help="Full offboarding: revoke OpenVPN + lock Kerberos (or --delete to permanently remove).")
def user_revoke(
    username: str = typer.Argument(..., help="Username to revoke/offboard."),
    delete: bool = typer.Option(False, "--delete", help="Permanently delete LDAP + Kerberos account instead of locking."),
    revoke_vpn: bool = typer.Option(True, "--revoke-vpn/--keep-vpn", help="Revoke OpenVPN certificate if VALID."),
    clear_2fa: bool = typer.Option(False, "--clear-2fa", help="Also remove 2FA TOTP state on login-server."),
    ca_password: Optional[str] = typer.Option(None, "--ca-password", help="OpenVPN CA passphrase."),
    force: bool = typer.Option(False, "-f", "--force", help="Skip confirmation prompt."),
    as_json: bool = typer.Option(False, "--json", help="Output result as JSON."),
) -> None:
    action_desc = "PERMANENTLY DELETE LDAP+Kerberos" if delete else "LOCK Kerberos"
    if not force:
        if not typer.confirm(f"Offboard '{username}' ({action_desc}, revoke_vpn={revoke_vpn}, clear_2fa={clear_2fa})?"):
            console.print("[yellow]Aborted.[/yellow]")
            raise typer.Exit(code=0)

    try:
        res = UserOrchestrator().offboard_user(
            username=username,
            delete_account=delete,
            revoke_vpn=revoke_vpn,
            clear_2fa=clear_2fa,
            ca_password=ca_password,
        )
    except Exception as exc:
        err_console.print(f"[bold red]Error during offboarding:[/bold red] {exc}")
        raise typer.Exit(code=1)

    if as_json:
        print(_dump_json(res))
        return

    console.print(f"[bold green]✔[/bold green] Offboarding finished for [cyan]{res.username}[/cyan]:")
    console.print(f"  VPN Revoked     : {res.vpn_revoked}" + (f" ({res.vpn_note})" if res.vpn_note else ""))
    console.print(f"  Kerberos Locked : {res.kerberos_locked}")
    console.print(f"  Account Deleted : {res.account_deleted}")
    if clear_2fa:
        console.print(f"  2FA Cleared     : {res.twofa_cleared}")


@user_app.command("audit", help="Detect inconsistencies across OpenLDAP, Kerberos, and OpenVPN.")
def user_audit(
    fast: bool = typer.Option(False, "--fast", help="Skip per-user Kerberos lock check."),
    as_json: bool = typer.Option(False, "--json", help="Output audit report as JSON."),
) -> None:
    try:
        report = UserOrchestrator().audit(fast=fast)
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    if as_json:
        print(_dump_json(report))
        return

    if not report.findings:
        console.print(f"[bold green]✔ Audit clean![/bold green] Checked {report.total_users} user(s) with 0 inconsistencies.")
        return

    table = Table(title=f"Cluster Identity Audit ({len(report.findings)} finding(s) across {report.total_users} users)")
    table.add_column("Severity", style="bold")
    table.add_column("Username", style="cyan bold", no_wrap=True)
    table.add_column("Code", style="magenta")
    table.add_column("Details", style="white")

    sev_style = {
        "HIGH": "[bold red]HIGH[/bold red]",
        "MEDIUM": "[bold yellow]MEDIUM[/bold yellow]",
        "INFO": "[blue]INFO[/blue]",
    }
    for f in report.findings:
        table.add_row(sev_style.get(f.severity, f.severity), f.username, f.code, f.message)
    console.print(table)
