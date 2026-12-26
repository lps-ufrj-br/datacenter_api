import email
import os
import stat
from pathlib import Path
from unittest.mock import MagicMock, patch

from datacenter.notify.mailer import EmailNotifier, SmtpConfig


def test_onboarding_email_preview_contains_tutorial_and_attachment(tmp_path: Path):
    ovpn = tmp_path / "maria.silva.ovpn"
    ovpn.write_text("client\nremote 146.164.147.6 3000\n", encoding="utf-8")

    notifier = EmailNotifier(config=SmtpConfig(user="cluster@lps.ufrj.br"))
    res = notifier.send_onboarding(
        username="maria.silva",
        full_name="Maria Silva",
        to_addr="maria.silva@lps.ufrj.br",
        krb_temp_password="TempKrbPass123",
        vpn_password="TempVpnPass456",
        ovpn_path=ovpn,
        split_email=False,
        preview_dir=tmp_path,
    )

    assert res.sent is False
    assert len(res.preview_files) == 1
    eml_path = Path(res.preview_files[0])
    assert stat.S_IMODE(os.stat(eml_path).st_mode) == 0o600

    msg = email.message_from_bytes(eml_path.read_bytes())
    assert "cluster@lps.ufrj.br" in msg["From"]
    assert msg["To"] == "maria.silva@lps.ufrj.br"

    attachments = [p.get_filename() for p in msg.walk() if p.get_filename()]
    assert "maria.silva.ovpn" in attachments

    body_text = ""
    for part in msg.walk():
        if part.get_content_type() == "text/plain":
            body_text += part.get_payload(decode=True).decode("utf-8")

    assert "Tunnelblick" in body_text
    assert "OpenVPN GUI" in body_text
    assert "network-manager-openvpn-gnome" in body_text
    assert "TempKrbPass123" in body_text
    assert "TempVpnPass456" in body_text


def test_onboarding_split_email_separates_passwords(tmp_path: Path):
    ovpn = tmp_path / "joao.pinto.ovpn"
    ovpn.write_text("client\n", encoding="utf-8")

    notifier = EmailNotifier(config=SmtpConfig(user="cluster@lps.ufrj.br"))
    res = notifier.send_onboarding(
        username="joao.pinto",
        full_name="Joao Pinto",
        to_addr="joao.pinto@lps.ufrj.br",
        krb_temp_password="SecretKrb99",
        vpn_password="SecretVpn88",
        ovpn_path=ovpn,
        split_email=True,
        preview_dir=tmp_path,
    )

    assert len(res.preview_files) == 2
    msg1 = email.message_from_bytes(Path(res.preview_files[0]).read_bytes())
    msg2 = email.message_from_bytes(Path(res.preview_files[1]).read_bytes())

    txt1 = "".join(
        p.get_payload(decode=True).decode("utf-8") for p in msg1.walk() if p.get_content_type() == "text/plain"
    )
    txt2 = "".join(
        p.get_payload(decode=True).decode("utf-8") for p in msg2.walk() if p.get_content_type() == "text/plain"
    )

    assert "SecretKrb99" not in txt1
    assert "SecretVpn88" not in txt1
    assert "SecretKrb99" in txt2
    assert "SecretVpn88" in txt2


@patch("datacenter.notify.mailer.smtplib.SMTP")
def test_smtp_dispatch_uses_starttls_and_login(mock_smtp_cls):
    mock_smtp = MagicMock()
    mock_smtp_cls.return_value.__enter__.return_value = mock_smtp

    cfg = SmtpConfig(host="smtp.gmail.com", port=587, use_tls=True, user="cluster@lps.ufrj.br", password="app-password")
    notifier = EmailNotifier(config=cfg)
    res = notifier.send_test("dest@lps.ufrj.br")

    assert res.sent is True
    mock_smtp.starttls.assert_called_once()
    mock_smtp.login.assert_called_once_with("cluster@lps.ufrj.br", "app-password")
    mock_smtp.send_message.assert_called_once()
