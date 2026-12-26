import json
import os
import stat
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from datacenter.client.ansible_client import RemoteCommandResult
from datacenter.identity.manager import AuthManager, UserOrchestrator, VpnManager
from datacenter.identity.models import AuthUserRecord, VpnClientRecord, VpnCreateLocalResult
from datacenter.notify.mailer import EmailNotifier, SmtpConfig


def test_vpn_status_priority_map():
    clients = [
        VpnClientRecord(name="joao.pinto", status="REVOKED"),
        VpnClientRecord(name="joao.pinto", status="VALID"),
        VpnClientRecord(name="old.user", status="REVOKED"),
    ]
    smap = VpnManager.build_status_map(clients)
    assert smap["joao.pinto"] == "VALID"
    assert smap["old.user"] == "REVOKED"


def test_user_360_and_audit_detects_inconsistencies():
    mock_auth = MagicMock(spec=AuthManager)
    mock_vpn = MagicMock(spec=VpnManager)
    mock_vpn.build_status_map = VpnManager.build_status_map

    mock_auth.list_users.return_value = [
        AuthUserRecord(uid="active.ok", cn="Active OK", uid_number=10001, in_ldap=True, in_kerberos=True, kerberos_locked=False),
        AuthUserRecord(uid="locked.vpn", cn="Locked VPN", uid_number=10002, in_ldap=True, in_kerberos=True, kerberos_locked=True),
        AuthUserRecord(uid="ldap.only", cn="LDAP Only", uid_number=10003, in_ldap=True, in_kerberos=False),
        AuthUserRecord(uid="krb.only", in_ldap=False, in_kerberos=True),
        AuthUserRecord(uid="no.vpn", cn="No VPN", uid_number=10004, in_ldap=True, in_kerberos=True),
    ]
    mock_vpn.list_clients.return_value = [
        VpnClientRecord(name="active.ok", status="VALID"),
        VpnClientRecord(name="locked.vpn", status="VALID"),
        VpnClientRecord(name="orphan.vpn", status="VALID"),
    ]

    orch = UserOrchestrator(auth_manager=mock_auth, vpn_manager=mock_vpn)
    users = orch.list_users_360()
    assert len(users) == 6

    report = orch.audit()
    codes = {(f.username, f.code) for f in report.findings}
    assert ("orphan.vpn", "VPN_VALID_NO_LDAP") in codes
    assert ("locked.vpn", "VPN_VALID_KRB_LOCKED") in codes
    assert ("ldap.only", "LDAP_WITHOUT_KERBEROS") in codes
    assert ("krb.only", "KERBEROS_WITHOUT_LDAP") in codes
    assert ("no.vpn", "ACTIVE_WITHOUT_VPN") in codes
    assert all(f.username != "active.ok" for f in report.findings)


def test_onboard_user_with_vpn_and_email_preview(tmp_path: Path):
    mock_auth = MagicMock(spec=AuthManager)
    mock_vpn = MagicMock(spec=VpnManager)

    mock_auth.create_user.return_value = {
        "uid": "maria.silva",
        "cn": "Maria Silva",
        "uid_number": 10150,
        "gid_number": 10000,
        "primary_group": "lps",
        "temporary_password": "KrbTempPass99",
    }

    fake_ovpn = tmp_path / "maria.silva.ovpn"
    fake_ovpn.write_text("client\ndev tun\n", encoding="utf-8")
    mock_vpn.create_client.return_value = VpnCreateLocalResult(
        username="maria.silva",
        password_protected=True,
        vpn_password="VpnPass88Secure",
        ovpn_local_path=str(fake_ovpn),
    )

    notifier = EmailNotifier(config=SmtpConfig(user="cluster@lps.ufrj.br"))
    orch = UserOrchestrator(auth_manager=mock_auth, vpn_manager=mock_vpn, notifier=notifier)

    res = orch.onboard_user(
        username="maria.silva",
        first_name="Maria",
        last_name="Silva",
        mail="maria.silva@lps.ufrj.br",
        output_dir=tmp_path,
        with_vpn=True,
        email_preview=True,
        split_email=True,
    )

    assert res.username == "maria.silva"
    assert res.uid_number == 10150
    assert res.vpn_created is True
    assert res.credentials_csv and Path(res.credentials_csv).is_file()
    assert res.credentials_json and Path(res.credentials_json).is_file()
    assert stat.S_IMODE(os.stat(res.credentials_csv).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(res.credentials_json).st_mode) == 0o600
    assert res.email_result is not None
    assert len(res.email_result.preview_files) == 2


def test_offboard_user_safe_lock_and_vpn_revoke():
    mock_auth = MagicMock(spec=AuthManager)
    mock_vpn = MagicMock(spec=VpnManager)
    mock_ansible = MagicMock()
    mock_vpn.build_status_map = VpnManager.build_status_map
    mock_vpn.list_clients.return_value = [VpnClientRecord(name="maria.silva", status="VALID")]
    mock_ansible.run_remote_command.return_value = {
        "login-server": RemoteCommandResult(host="login-server", rc=0)
    }

    orch = UserOrchestrator(auth_manager=mock_auth, vpn_manager=mock_vpn, ansible_client=mock_ansible)
    res = orch.offboard_user("maria.silva", delete_account=False, revoke_vpn=True, clear_2fa=True)

    assert res.vpn_revoked is True
    assert res.kerberos_locked is True
    assert res.account_deleted is False
    assert res.twofa_cleared is True
    mock_auth.lock_user.assert_called_once_with("maria.silva")
    mock_auth.delete_user.assert_not_called()
    mock_vpn.revoke_client.assert_called_once()


def test_vpn_manager_direct_docker_exec_list_create_and_sync_ldap(tmp_path: Path):
    mock_ansible = MagicMock()
    list_csv = (
        "name,begin,end,status\n"
        "joao.pinto,Jan  1 00:00:00 2025 GMT,Jan  1 00:00:00 2035 GMT,VALID\n"
        "old.user,Jan  1 00:00:00 2024 GMT,Jan  1 00:00:00 2034 GMT,REVOKED\n"
    )

    def fake_run_remote(host, command, become=True, env=None, quiet=True):
        if "ovpn_listclients" in command:
            return {"vpn-server": RemoteCommandResult(host="vpn-server", rc=0, stdout=list_csv)}
        if "build-client-full" in command:
            # Verify secrets were passed via env, NOT exposed in the command string!
            assert env and "EASYRSA_PASSIN" in env and "EASYRSA_PASSOUT" in env
            assert "SecretCA" not in command
            return {"vpn-server": RemoteCommandResult(host="vpn-server", rc=0, stdout="OK")}
        if "ovpn_getclient" in command:
            return {"vpn-server": RemoteCommandResult(host="vpn-server", rc=0, stdout="client\ndev tun\nremote 146.164.147.6 3000\n")}
        return {"vpn-server": RemoteCommandResult(host="vpn-server", rc=0, stdout="")}

    mock_ansible.run_remote_command.side_effect = fake_run_remote

    vpn = VpnManager(ansible_client=mock_ansible)
    clients = vpn.list_clients()
    assert len(clients) == 2
    assert clients[0].name == "joao.pinto" and clients[0].status == "VALID"

    mock_auth = MagicMock(spec=AuthManager)
    mock_auth.list_users.return_value = [
        AuthUserRecord(uid="joao.pinto", cn="Joao Pinto", mail="joao@lps.ufrj.br", in_ldap=True, groups=["lps"]),
        AuthUserRecord(uid="old.user", cn="Old User", in_ldap=True, groups=["lps"]),
        AuthUserRecord(uid="maria.silva", cn="Maria Silva", mail="maria@lps.ufrj.br", in_ldap=True, groups=["lps"]),
    ]

    summary = vpn.sync_ldap(
        output_dir=tmp_path,
        auth_manager=mock_auth,
        ca_password="SecretCA",
        dry_run=False,
    )
    assert summary.created_count == 1
    assert summary.skipped_count == 2
    assert summary.failed_count == 0
    ovpn_file = tmp_path / "maria.silva.ovpn"
    assert ovpn_file.is_file()
    assert stat.S_IMODE(os.stat(ovpn_file).st_mode) == 0o600
    assert "remote 146.164.147.6 3000" in ovpn_file.read_text(encoding="utf-8")
    assert summary.csv_path and Path(summary.csv_path).is_file()
    assert summary.json_path and Path(summary.json_path).is_file()
