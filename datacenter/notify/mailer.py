from __future__ import annotations

import getpass
import os
import smtplib
import sys
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from typing import Any, Dict, List, Optional

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from pydantic import BaseModel, Field

from datacenter import get_templates_path


class SmtpConfig(BaseModel):
    host: str = "smtp.gmail.com"
    port: int = 587
    use_tls: bool = True
    use_ssl: bool = False
    user: str = "cluster@lps.ufrj.br"
    password: str = ""
    from_name: str = "LPS / UFRJ Cluster Administration"
    reply_to: str = "cluster@lps.ufrj.br"
    default_cc: Optional[str] = "cluster@lps.ufrj.br"
    login_host: str = "login-server.lps.ufrj.br"

    @classmethod
    def from_env(cls, prompt_password: bool = False) -> SmtpConfig:
        pw = os.environ.get("SMTP_PASSWORD", "")
        user = os.environ.get("SMTP_USER", "cluster@lps.ufrj.br")
        if prompt_password and not pw and sys.stdin.isatty():
            pw = getpass.getpass(f"Enter SMTP_PASSWORD for {user}: ")
            if pw:
                os.environ["SMTP_PASSWORD"] = pw

        use_tls_raw = os.environ.get("SMTP_USE_TLS", "true").strip().lower()
        use_ssl_raw = os.environ.get("SMTP_USE_SSL", "false").strip().lower()
        port_raw = os.environ.get("SMTP_PORT", "587").strip()
        default_cc = os.environ.get("SMTP_DEFAULT_CC", "cluster@lps.ufrj.br").strip() or None

        return cls(
            host=os.environ.get("SMTP_HOST", "smtp.gmail.com").strip(),
            port=int(port_raw) if port_raw.isdigit() else 587,
            use_tls=use_tls_raw in ("1", "true", "yes"),
            use_ssl=use_ssl_raw in ("1", "true", "yes"),
            user=user.strip(),
            password=pw,
            from_name=os.environ.get("SMTP_FROM_NAME", "LPS / UFRJ Cluster Administration").strip(),
            reply_to=os.environ.get("SMTP_REPLY_TO", user).strip(),
            default_cc=default_cc,
            login_host=os.environ.get("LOGIN_SERVER_HOST", "login-server.lps.ufrj.br").strip(),
        )


class EmailDeliveryResult(BaseModel):
    recipient: str
    cc: Optional[str] = None
    subjects: List[str] = Field(default_factory=list)
    sent: bool = False
    preview_files: List[str] = Field(default_factory=list)
    error: Optional[str] = None


class EmailNotifier:
    """Renders Jinja2 email templates and dispatches emails via SMTP (cluster@lps.ufrj.br)."""

    def __init__(
        self,
        config: Optional[SmtpConfig] = None,
        templates_dir: Optional[str] = None,
    ) -> None:
        self.config = config or SmtpConfig.from_env(prompt_password=False)
        tdir = templates_dir or os.path.join(get_templates_path(), "emails")
        self.env = Environment(
            loader=FileSystemLoader(tdir),
            undefined=StrictUndefined,
            autoescape=False,
        )

    def _build_message(
        self,
        to_addr: str,
        subject: str,
        text_body: str,
        html_body: Optional[str] = None,
        cc_addr: Optional[str] = None,
        attachment: Optional[Path] = None,
    ) -> EmailMessage:
        msg = EmailMessage()
        msg["From"] = formataddr((self.config.from_name, self.config.user))
        msg["To"] = to_addr
        if cc_addr:
            msg["Cc"] = cc_addr
        if self.config.reply_to:
            msg["Reply-To"] = self.config.reply_to
        msg["Subject"] = subject

        msg.set_content(text_body, subtype="plain", charset="utf-8")
        if html_body:
            msg.add_alternative(html_body, subtype="html", charset="utf-8")

        if attachment is not None:
            data = attachment.read_bytes()
            msg.add_attachment(
                data,
                maintype="application",
                subtype="x-openvpn-profile",
                filename=attachment.name,
            )
        return msg

    def _dispatch(self, messages: List[EmailMessage]) -> None:
        cfg = self.config
        if not cfg.password and sys.stdin.isatty():
            cfg.password = getpass.getpass(f"Enter SMTP_PASSWORD for {cfg.user}: ")
            if cfg.password:
                os.environ["SMTP_PASSWORD"] = cfg.password

        if cfg.use_ssl:
            with smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=20) as smtp:
                if cfg.user and cfg.password:
                    smtp.login(cfg.user, cfg.password)
                for msg in messages:
                    smtp.send_message(msg)
        else:
            with smtplib.SMTP(cfg.host, cfg.port, timeout=20) as smtp:
                smtp.ehlo()
                if cfg.use_tls:
                    smtp.starttls()
                    smtp.ehlo()
                if cfg.user and cfg.password:
                    smtp.login(cfg.user, cfg.password)
                for msg in messages:
                    smtp.send_message(msg)

    def _save_preview(self, preview_dir: Path, stem: str, messages: List[EmailMessage]) -> List[str]:
        preview_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(preview_dir, 0o700)
        written: List[str] = []
        for idx, msg in enumerate(messages, start=1):
            suffix = "" if len(messages) == 1 else f"_{idx}"
            eml_path = preview_dir / f"{stem}{suffix}.eml"
            eml_path.write_bytes(msg.as_bytes())
            os.chmod(eml_path, 0o600)
            written.append(str(eml_path.resolve()))
        return written

    def send_onboarding(
        self,
        username: str,
        full_name: str,
        to_addr: str,
        krb_temp_password: Optional[str] = None,
        vpn_password: Optional[str] = None,
        ovpn_path: Optional[Path] = None,
        split_email: bool = False,
        cc_addr: Optional[str] = None,
        preview_dir: Optional[Path] = None,
    ) -> EmailDeliveryResult:
        resolved_cc = cc_addr if cc_addr is not None else self.config.default_cc
        has_vpn = ovpn_path is not None
        ctx: Dict[str, Any] = {
            "username": username,
            "full_name": full_name or username,
            "mail": to_addr,
            "login_host": self.config.login_host,
            "reply_to": self.config.reply_to,
            "krb_temp_password": krb_temp_password,
            "vpn_password": vpn_password,
            "has_vpn": has_vpn,
            "ovpn_filename": ovpn_path.name if ovpn_path else f"{username}.ovpn",
            "split_email": split_email,
        }

        txt_body = self.env.get_template("onboarding.txt.j2").render(**ctx)
        html_body = self.env.get_template("onboarding.html.j2").render(**ctx)

        subj1 = f"[LPS/UFRJ] Bem-vindo(a) ao Cluster Caloba — Acesso ({username})"
        msg1 = self._build_message(
            to_addr=to_addr,
            subject=subj1,
            text_body=txt_body,
            html_body=html_body,
            cc_addr=resolved_cc,
            attachment=ovpn_path,
        )
        messages = [msg1]
        subjects = [subj1]

        if split_email and (krb_temp_password or vpn_password):
            cred_body = self.env.get_template("onboarding_credentials.txt.j2").render(**ctx)
            subj2 = f"[LPS/UFRJ] Suas Senhas Iniciais — Cluster Caloba ({username})"
            msg2 = self._build_message(
                to_addr=to_addr,
                subject=subj2,
                text_body=cred_body,
                cc_addr=resolved_cc,
            )
            messages.append(msg2)
            subjects.append(subj2)

        if preview_dir is not None:
            files = self._save_preview(preview_dir, f"{username}_onboarding", messages)
            return EmailDeliveryResult(
                recipient=to_addr,
                cc=resolved_cc,
                subjects=subjects,
                sent=False,
                preview_files=files,
            )

        self._dispatch(messages)
        return EmailDeliveryResult(
            recipient=to_addr,
            cc=resolved_cc,
            subjects=subjects,
            sent=True,
        )

    def send_vpn_only(
        self,
        username: str,
        full_name: str,
        to_addr: str,
        ovpn_path: Path,
        vpn_password: Optional[str] = None,
        split_email: bool = False,
        cc_addr: Optional[str] = None,
        preview_dir: Optional[Path] = None,
    ) -> EmailDeliveryResult:
        resolved_cc = cc_addr if cc_addr is not None else self.config.default_cc
        ctx: Dict[str, Any] = {
            "username": username,
            "full_name": full_name or username,
            "reply_to": self.config.reply_to,
            "vpn_password": vpn_password,
            "krb_temp_password": None,
            "ovpn_filename": ovpn_path.name,
            "split_email": split_email,
        }
        txt_body = self.env.get_template("vpn_only.txt.j2").render(**ctx)
        subj1 = f"[LPS/UFRJ] Acesso OpenVPN — Perfil ({username})"
        messages = [
            self._build_message(
                to_addr=to_addr,
                subject=subj1,
                text_body=txt_body,
                cc_addr=resolved_cc,
                attachment=ovpn_path,
            )
        ]
        subjects = [subj1]

        if split_email and vpn_password:
            cred_body = self.env.get_template("onboarding_credentials.txt.j2").render(**ctx)
            subj2 = f"[LPS/UFRJ] Senha da Chave OpenVPN ({username})"
            messages.append(
                self._build_message(to_addr=to_addr, subject=subj2, text_body=cred_body, cc_addr=resolved_cc)
            )
            subjects.append(subj2)

        if preview_dir is not None:
            files = self._save_preview(preview_dir, f"{username}_vpn", messages)
            return EmailDeliveryResult(
                recipient=to_addr, cc=resolved_cc, subjects=subjects, sent=False, preview_files=files
            )

        self._dispatch(messages)
        return EmailDeliveryResult(recipient=to_addr, cc=resolved_cc, subjects=subjects, sent=True)

    def send_password_reset(
        self,
        username: str,
        full_name: str,
        to_addr: str,
        krb_temp_password: str,
        cc_addr: Optional[str] = None,
        preview_dir: Optional[Path] = None,
    ) -> EmailDeliveryResult:
        resolved_cc = cc_addr if cc_addr is not None else self.config.default_cc
        ctx: Dict[str, Any] = {
            "username": username,
            "full_name": full_name or username,
            "login_host": self.config.login_host,
            "reply_to": self.config.reply_to,
            "krb_temp_password": krb_temp_password,
        }
        txt_body = self.env.get_template("password_reset.txt.j2").render(**ctx)
        subj = f"[LPS/UFRJ] Redefinição de Senha — Cluster Caloba ({username})"
        msg = self._build_message(to_addr=to_addr, subject=subj, text_body=txt_body, cc_addr=resolved_cc)

        if preview_dir is not None:
            files = self._save_preview(preview_dir, f"{username}_password_reset", [msg])
            return EmailDeliveryResult(
                recipient=to_addr, cc=resolved_cc, subjects=[subj], sent=False, preview_files=files
            )

        self._dispatch([msg])
        return EmailDeliveryResult(recipient=to_addr, cc=resolved_cc, subjects=[subj], sent=True)

    def send_test(self, to_addr: str, preview_dir: Optional[Path] = None) -> EmailDeliveryResult:
        subj = "[LPS/UFRJ] Teste de Envio SMTP — play CLI"
        body = (
            "Este é um e-mail de teste enviado automaticamente pelo `play notify test`\n"
            f"utilizando a conta {self.config.user} via {self.config.host}:{self.config.port}.\n\n"
            "Equipe de Infraestrutura — LPS / UFRJ\n"
        )
        msg = self._build_message(to_addr=to_addr, subject=subj, text_body=body, cc_addr=None)
        if preview_dir is not None:
            files = self._save_preview(preview_dir, "smtp_test", [msg])
            return EmailDeliveryResult(recipient=to_addr, subjects=[subj], sent=False, preview_files=files)
        self._dispatch([msg])
        return EmailDeliveryResult(recipient=to_addr, subjects=[subj], sent=True)
