from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from datacenter.notify.mailer import EmailNotifier, SmtpConfig

console = Console()
err_console = Console(stderr=True)

notify_app = typer.Typer(
    name="notify",
    help="Inspect and test SMTP email notifications (cluster@lps.ufrj.br).",
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)


@notify_app.command("config", help="Display current SMTP configuration (password masked).")
def notify_config() -> None:
    cfg = SmtpConfig.from_env(prompt_password=False)
    table = Table(title="SMTP Notification Configuration")
    table.add_column("Setting", style="cyan bold")
    table.add_column("Value", style="white")
    table.add_row("SMTP_HOST", cfg.host)
    table.add_row("SMTP_PORT", str(cfg.port))
    table.add_row("SMTP_USE_TLS / SSL", f"TLS={cfg.use_tls} / SSL={cfg.use_ssl}")
    table.add_row("SMTP_USER", cfg.user)
    table.add_row("SMTP_PASSWORD", "[green]configured[/green]" if cfg.password else "[yellow]not set (will prompt)[/yellow]")
    table.add_row("SMTP_FROM_NAME", cfg.from_name)
    table.add_row("SMTP_REPLY_TO", cfg.reply_to)
    table.add_row("SMTP_DEFAULT_CC", cfg.default_cc or "-")
    console.print(table)


@notify_app.command("test", help="Send a test email (or render a local .eml preview) to verify SMTP settings.")
def notify_test(
    to: str = typer.Option(..., "--to", help="Destination email address for the test message."),
    preview_dir: Optional[Path] = typer.Option(None, "--preview-dir", help="Save .eml preview locally instead of connecting to SMTP."),
) -> None:
    cfg = SmtpConfig.from_env(prompt_password=(preview_dir is None))
    notifier = EmailNotifier(config=cfg)
    try:
        res = notifier.send_test(to_addr=to, preview_dir=preview_dir)
    except Exception as exc:
        err_console.print(f"[bold red]SMTP test failed:[/bold red] {exc}")
        raise typer.Exit(code=1)

    if res.preview_files:
        console.print(f"[bold blue]Preview saved:[/bold blue] {', '.join(res.preview_files)}")
    else:
        console.print(f"[bold green]✔[/bold green] Test email sent from [cyan]{cfg.user}[/cyan] to [cyan]{to}[/cyan]!")
