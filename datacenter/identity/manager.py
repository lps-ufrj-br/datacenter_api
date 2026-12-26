from __future__ import annotations

import csv
import getpass
import json
import os
import re
import secrets
import shlex
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from datacenter.client.ansible_client import AnsibleClient
from datacenter.identity.models import (
    AuditFinding,
    AuditReport,
    AuthUserRecord,
    ClusterUser360,
    LdapGroupRecord,
    OffboardingResult,
    OnboardingResult,
    VpnClientRecord,
    VpnCreateLocalResult,
    VpnSyncLocalSummary,
)
from datacenter.notify.mailer import EmailDeliveryResult, EmailNotifier, SmtpConfig

_PW_UPPER = "ABCDEFGHJKLMNPQRSTUVWXYZ"
_PW_LOWER = "abcdefghijkmnopqrstuvwxyz"
_PW_DIGITS = "23456789"
_PW_ALPHABET = _PW_UPPER + _PW_LOWER + _PW_DIGITS


def generate_secure_password(length: int = 16) -> str:
    if length < 4:
        raise ValueError("Password length must be >= 4 characters.")
    chars = [
        secrets.choice(_PW_UPPER),
        secrets.choice(_PW_LOWER),
        secrets.choice(_PW_DIGITS),
    ]
    chars.extend(secrets.choice(_PW_ALPHABET) for _ in range(length - len(chars)))
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def validate_username(username: str) -> str:
    clean = username.strip().lower()
    if not re.match(r"^[a-z][a-z0-9._-]{1,31}$", clean):
        raise ValueError(
            f"Invalid username '{username}': use lowercase letters, digits, '.', '_' or '-' (e.g. 'joao.pinto')."
        )
    return clean


def _model_json(model: Any) -> str:
    if hasattr(model, "model_dump"):
        return json.dumps(model.model_dump(mode="json"), indent=2)
    return json.dumps(json.loads(model.json()), indent=2)


def _resolve_ca_password(explicit: Optional[str]) -> Optional[str]:
    pw = explicit or os.environ.get("OPENVPN_CA_PASS") or ""
    if not pw and sys.stdin.isatty():
        pw = getpass.getpass("Enter OpenVPN CA passphrase (leave empty if CA has no passphrase): ")
        if pw:
            os.environ["OPENVPN_CA_PASS"] = pw
    return pw or None


class AuthManager:
    """Remote controller for `/usr/local/sbin/auth-user` and `auth-backup` on auth-server."""

    def __init__(
        self,
        ansible_client: Optional[AnsibleClient] = None,
        host: str = "auth-server",
    ) -> None:
        self.ansible = ansible_client or AnsibleClient()
        self.host = host

    def list_users(self, fast: bool = False) -> List[AuthUserRecord]:
        cmd = "/usr/local/sbin/auth-user list --json" + (" --fast" if fast else "")
        data = self.ansible.run_remote_json(self.host, cmd, become=True)
        return [AuthUserRecord(**u) for u in data.get("users", [])]

    def list_groups(self) -> List[LdapGroupRecord]:
        data = self.ansible.run_remote_json(self.host, "/usr/local/sbin/auth-user groups --json", become=True)
        return [LdapGroupRecord(**g) for g in data.get("groups", [])]

    def create_user(
        self,
        username: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        mail: Optional[str] = None,
        group: str = "lps",
        extra_groups: Optional[List[str]] = None,
        shell: str = "/bin/bash",
        uid_number: Optional[int] = None,
        policy: str = "user",
        password: Optional[str] = None,
        need_change: bool = True,
        kerberos_only: bool = False,
        ldap_only: bool = False,
    ) -> Dict[str, Any]:
        uid = validate_username(username)
        parts = ["/usr/local/sbin/auth-user", "create", uid, "--json", "--group", group, "--shell", shell, "--policy", policy]
        if first_name:
            parts.extend(["--first-name", first_name])
        if last_name:
            parts.extend(["--last-name", last_name])
        if mail:
            parts.extend(["--mail", mail])
        for eg in extra_groups or []:
            parts.extend(["--extra-group", eg])
        if uid_number is not None:
            parts.extend(["--uid-number", str(uid_number)])
        if password:
            parts.extend(["--password", password])
        else:
            parts.append("--random-password")
        parts.append("--need-change" if need_change else "--no-need-change")
        if kerberos_only:
            parts.append("--kerberos-only")
        if ldap_only:
            parts.append("--ldap-only")

        cmd = " ".join(shlex.quote(p) for p in parts)
        return self.ansible.run_remote_json(self.host, cmd, become=True)

    def update_user(
        self,
        username: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        mail: Optional[str] = None,
        shell: Optional[str] = None,
        add_groups: Optional[List[str]] = None,
        remove_groups: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        uid = validate_username(username)
        parts = ["/usr/local/sbin/auth-user", "update", uid, "--json"]
        if first_name is not None:
            parts.extend(["--first-name", first_name])
        if last_name is not None:
            parts.extend(["--last-name", last_name])
        if mail is not None:
            parts.extend(["--mail", mail])
        if shell is not None:
            parts.extend(["--shell", shell])
        for g in add_groups or []:
            parts.extend(["--add-group", g])
        for g in remove_groups or []:
            parts.extend(["--remove-group", g])
        cmd = " ".join(shlex.quote(p) for p in parts)
        return self.ansible.run_remote_json(self.host, cmd, become=True)

    def reset_password(
        self,
        username: str,
        password: Optional[str] = None,
        need_change: bool = True,
    ) -> Dict[str, Any]:
        uid = validate_username(username)
        parts = ["/usr/local/sbin/auth-user", "reset-password", uid, "--json"]
        if password:
            parts.extend(["--password", password])
        else:
            parts.append("--random-password")
        parts.append("--need-change" if need_change else "--no-need-change")
        cmd = " ".join(shlex.quote(p) for p in parts)
        return self.ansible.run_remote_json(self.host, cmd, become=True)

    def lock_user(self, username: str) -> Dict[str, Any]:
        uid = validate_username(username)
        cmd = f"/usr/local/sbin/auth-user lock {shlex.quote(uid)} --json"
        return self.ansible.run_remote_json(self.host, cmd, become=True)

    def unlock_user(self, username: str) -> Dict[str, Any]:
        uid = validate_username(username)
        cmd = f"/usr/local/sbin/auth-user unlock {shlex.quote(uid)} --json"
        return self.ansible.run_remote_json(self.host, cmd, become=True)

    def delete_user(self, username: str, keep_ldap: bool = False, keep_krb: bool = False) -> Dict[str, Any]:
        uid = validate_username(username)
        parts = ["/usr/local/sbin/auth-user", "delete", uid, "--force", "--json"]
        if keep_ldap:
            parts.append("--keep-ldap")
        if keep_krb:
            parts.append("--keep-krb")
        cmd = " ".join(shlex.quote(p) for p in parts)
        return self.ansible.run_remote_json(self.host, cmd, become=True)

    def backup(self) -> str:
        results = self.ansible.run_remote_command(self.host, "/usr/local/sbin/auth-backup dump", become=True)
        res = results.get(self.host) or (next(iter(results.values())) if results else None)
        if not res or not res.ok:
            err = res.stderr if res else f"No host matched {self.host}"
            raise RuntimeError(f"auth-backup failed: {err}")
        return res.stdout


class VpnManager:
    """
    Direct Docker controller for OpenVPN on vpn-server.
    Executes OpenVPN/EasyRSA commands directly inside the running `openvpn` container
    via `docker exec` (with automatic `docker run --rm` fallback if stopped), requiring
    zero Python tools or temporary credential files on vpn-server.
    """

    def __init__(
        self,
        ansible_client: Optional[AnsibleClient] = None,
        host: str = "vpn-server",
        container_name: Optional[str] = None,
        image: Optional[str] = None,
        volume_dir: Optional[str] = None,
        backup_dir: Optional[str] = None,
    ) -> None:
        self.ansible = ansible_client or AnsibleClient()
        self.host = host
        self.container_name = container_name or os.environ.get("OPENVPN_CONTAINER_NAME", "openvpn")
        self.image = image or os.environ.get("OPENVPN_IMAGE", "kylemanna/openvpn")
        self.volume_dir = volume_dir or os.environ.get("OPENVPN_VOLUME_DIR", "/mnt/market_place/volumes/openvpn")
        self.backup_dir = backup_dir or os.environ.get("OPENVPN_BACKUP_DIR", "/mnt/market_place/backups/openvpn")

    def _run_in_container(
        self,
        args: List[str],
        container_env: Optional[Dict[str, str]] = None,
    ) -> str:
        """
        Run a command inside the OpenVPN container via `docker exec` (or `docker run --rm`
        if the container is not running). Secrets in `container_env` are forwarded via
        environment variables (`-e VAR`) rather than inline CLI arguments.
        """
        env_flags = " ".join(f"-e {shlex.quote(k)}" for k in (container_env or {}).keys())
        args_str = " ".join(shlex.quote(a) for a in args)
        q_cname = shlex.quote(self.container_name)
        q_vol = shlex.quote(f"{self.volume_dir}:/etc/openvpn")
        q_img = shlex.quote(self.image)

        cmd = (
            f'if [ "$(docker inspect -f \'{{{{.State.Running}}}}\' {q_cname} 2>/dev/null)" = "true" ]; then '
            f'docker exec {env_flags} {q_cname} {args_str}; '
            f'else '
            f'docker run --rm {env_flags} -v {q_vol} {q_img} {args_str}; '
            f'fi'
        )
        results = self.ansible.run_remote_command(
            self.host,
            cmd,
            become=True,
            env=container_env or {},
            quiet=True,
        )
        res = results.get(self.host) or (next(iter(results.values())) if results else None)
        if not res or not res.ok:
            detail = (res.stderr.strip() or res.stdout.strip()) if res else f"No host matched {self.host}"
            raise RuntimeError(f"OpenVPN container command failed ({' '.join(args[:2])}): {detail}")
        return res.stdout

    @staticmethod
    def parse_clients_csv(stdout: str) -> List[VpnClientRecord]:
        """Parse `ovpn_listclients` CSV output: name,begin,end,status."""
        clients: List[VpnClientRecord] = []
        for raw_line in stdout.splitlines():
            line = raw_line.strip()
            if not line or line.lower().startswith("name,begin,end,status"):
                continue
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 4:
                clients.append(
                    VpnClientRecord(
                        name=parts[0],
                        begin=parts[1],
                        end=parts[2],
                        status=parts[3].upper(),
                    )
                )
        return clients

    def list_clients(self, status: Optional[str] = None) -> List[VpnClientRecord]:
        stdout = self._run_in_container(["ovpn_listclients"])
        clients = self.parse_clients_csv(stdout)
        if status:
            want = status.strip().upper()
            clients = [c for c in clients if c.status == want]
        return clients

    @staticmethod
    def build_status_map(clients: List[VpnClientRecord]) -> Dict[str, str]:
        priority = {"VALID": 3, "EXPIRED": 2, "REVOKED": 1}
        status_map: Dict[str, str] = {}
        for c in clients:
            st = c.status.upper()
            prev = status_map.get(c.name)
            if prev is None or priority.get(st, 0) > priority.get(prev, 0):
                status_map[c.name] = st
        return status_map

    def cleanup_stale_pki_files(self, username: str) -> None:
        uid = validate_username(username)
        self._run_in_container([
            "rm",
            "-f",
            f"/etc/openvpn/pki/reqs/{uid}.req",
            f"/etc/openvpn/pki/private/{uid}.key",
            f"/etc/openvpn/pki/issued/{uid}.crt",
        ])

    def get_client(self, username: str, output_path: Path) -> Path:
        uid = validate_username(username)
        ovpn_content = self._run_in_container(["ovpn_getclient", uid])
        if not ovpn_content.strip():
            raise RuntimeError(f"Empty .ovpn returned by ovpn_getclient for '{uid}'.")
        dest = Path(output_path).resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(ovpn_content if ovpn_content.endswith("\n") else ovpn_content + "\n", encoding="utf-8")
        os.chmod(dest, 0o600)
        return dest

    def create_client(
        self,
        username: str,
        output_dir: Path,
        password: Optional[str] = None,
        random_password: bool = True,
        password_length: int = 16,
        nopass: bool = False,
        ca_password: Optional[str] = None,
    ) -> VpnCreateLocalResult:
        uid = validate_username(username)
        ca_pw = _resolve_ca_password(ca_password)

        client_pw: Optional[str] = None
        if not nopass:
            client_pw = password if password is not None else (
                generate_secure_password(password_length) if random_password else None
            )
            if client_pw is None:
                raise ValueError("Provide --password, --random-password, or --nopass.")
            if len(client_pw) < 4:
                raise ValueError("EasyRSA requires client password length >= 4 characters.")

        container_env: Dict[str, str] = {}
        if ca_pw:
            container_env["EASYRSA_PASSIN"] = f"pass:{ca_pw}"
        if client_pw:
            container_env["EASYRSA_PASSOUT"] = f"pass:{client_pw}"

        easyrsa_args = ["easyrsa", "--batch", "build-client-full", uid]
        if nopass:
            easyrsa_args.append("nopass")

        self._run_in_container(easyrsa_args, container_env=container_env)

        output_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(output_dir, 0o700)
        local_ovpn = self.get_client(uid, output_dir / f"{uid}.ovpn")

        return VpnCreateLocalResult(
            username=uid,
            password_protected=not nopass,
            vpn_password=client_pw,
            ovpn_local_path=str(local_ovpn),
        )

    def revoke_client(
        self,
        username: str,
        remove: bool = True,
        ca_password: Optional[str] = None,
    ) -> str:
        uid = validate_username(username)
        ca_pw = _resolve_ca_password(ca_password)
        args = ["ovpn_revokeclient", uid]
        if remove:
            args.append("remove")
        env = {"EASYRSA_PASSIN": f"pass:{ca_pw}"} if ca_pw else {}
        return self._run_in_container(args, container_env=env)

    def sync_ldap(
        self,
        output_dir: Path,
        auth_manager: Optional[AuthManager] = None,
        group: Optional[str] = None,
        exclude: Optional[List[str]] = None,
        only: Optional[List[str]] = None,
        recreate_revoked: bool = False,
        recreate_expired: bool = False,
        password_length: int = 16,
        nopass: bool = False,
        ca_password: Optional[str] = None,
        dry_run: bool = False,
    ) -> VpnSyncLocalSummary:
        """
        Sync LDAP users (queried via AuthManager on auth-server) directly against the
        OpenVPN container via `docker exec`, writing all `.ovpn` and credentials strictly
        on the local admin workstation (chmod 0700/0600).
        """
        auth = auth_manager or AuthManager(ansible_client=self.ansible)
        ldap_users = [u for u in auth.list_users(fast=True) if u.in_ldap]
        vpn_map = self.build_status_map(self.list_clients())

        excluded_set = {p.strip() for item in (exclude or []) for p in item.split(",") if p.strip()}
        only_set = {p.strip() for item in (only or []) for p in item.split(",") if p.strip()}

        filtered: List[AuthUserRecord] = []
        for u in ldap_users:
            if group and group not in u.groups and u.primary_group != group:
                continue
            if only_set and u.uid not in only_set:
                continue
            if u.uid in excluded_set:
                continue
            filtered.append(u)

        to_create: List[tuple[AuthUserRecord, Optional[str]]] = []
        entries: List[Dict[str, Any]] = []

        for u in filtered:
            st = vpn_map.get(u.uid)
            if st == "VALID":
                entries.append({
                    "username": u.uid, "full_name": u.cn, "mail": u.mail,
                    "status": "SKIPPED_VALID", "password": None, "ovpn_file": None, "error": None,
                })
                continue
            if st == "REVOKED" and not recreate_revoked:
                entries.append({
                    "username": u.uid, "full_name": u.cn, "mail": u.mail,
                    "status": "SKIPPED_REVOKED", "password": None, "ovpn_file": None, "error": None,
                })
                continue
            if st == "EXPIRED" and not recreate_expired:
                entries.append({
                    "username": u.uid, "full_name": u.cn, "mail": u.mail,
                    "status": "SKIPPED_EXPIRED", "password": None, "ovpn_file": None, "error": None,
                })
                continue
            to_create.append((u, st))

        if dry_run:
            for u, _ in to_create:
                entries.append({
                    "username": u.uid,
                    "full_name": u.cn,
                    "mail": u.mail,
                    "status": "WOULD_CREATE",
                    "password": "<random>" if not nopass else "(nopass)",
                    "ovpn_file": str((output_dir / f"{u.uid}.ovpn").resolve()),
                    "error": None,
                })
            entries.sort(key=lambda e: e["username"].lower())
            return VpnSyncLocalSummary(
                output_dir=str(output_dir.resolve()),
                dry_run=True,
                created_count=len(to_create),
                skipped_count=len(entries) - len(to_create),
                failed_count=0,
                entries=entries,
            )

        ca_pw = _resolve_ca_password(ca_password) if to_create else None
        created_count = 0
        failed_count = 0

        if to_create:
            output_dir.mkdir(parents=True, exist_ok=True)
            os.chmod(output_dir, 0o700)

        for u, existing_st in to_create:
            try:
                if existing_st in ("REVOKED", "EXPIRED"):
                    self.cleanup_stale_pki_files(u.uid)
                res = self.create_client(
                    username=u.uid,
                    output_dir=output_dir,
                    password=None,
                    random_password=not nopass,
                    password_length=password_length,
                    nopass=nopass,
                    ca_password=ca_pw,
                )
                entries.append({
                    "username": u.uid,
                    "full_name": u.cn,
                    "mail": u.mail,
                    "status": "CREATED",
                    "password": res.vpn_password,
                    "ovpn_file": res.ovpn_local_path,
                    "error": None,
                })
                created_count += 1
            except Exception as exc:
                entries.append({
                    "username": u.uid,
                    "full_name": u.cn,
                    "mail": u.mail,
                    "status": "FAILED",
                    "password": None,
                    "ovpn_file": None,
                    "error": str(exc),
                })
                failed_count += 1

        entries.sort(key=lambda e: e["username"].lower())
        skipped_count = len(entries) - created_count - failed_count

        csv_path_str: Optional[str] = None
        json_path_str: Optional[str] = None
        if to_create:
            csv_path = output_dir / "credentials.csv"
            with csv_path.open("w", encoding="utf-8", newline="") as fh:
                writer = csv.writer(fh)
                writer.writerow(["username", "full_name", "mail", "status", "password", "ovpn_file", "error"])
                for e in entries:
                    writer.writerow([
                        e["username"], e["full_name"], e["mail"] or "", e["status"],
                        e["password"] or "", e["ovpn_file"] or "", e["error"] or "",
                    ])
            os.chmod(csv_path, 0o600)
            csv_path_str = str(csv_path.resolve())

            summary = VpnSyncLocalSummary(
                output_dir=str(output_dir.resolve()),
                dry_run=False,
                created_count=created_count,
                skipped_count=skipped_count,
                failed_count=failed_count,
                entries=entries,
                csv_path=csv_path_str,
            )
            json_path = output_dir / "credentials.json"
            summary.json_path = str(json_path.resolve())
            json_path.write_text(_model_json(summary) + "\n", encoding="utf-8")
            os.chmod(json_path, 0o600)
            return summary

        return VpnSyncLocalSummary(
            output_dir=str(output_dir.resolve()),
            dry_run=False,
            created_count=0,
            skipped_count=skipped_count,
            failed_count=0,
            entries=entries,
        )

    def backup(self) -> str:
        q_vol = shlex.quote(self.volume_dir)
        q_bkp = shlex.quote(self.backup_dir)
        cmd = (
            'if [ -x /usr/local/sbin/vpn-backup ]; then '
            '  /usr/local/sbin/vpn-backup dump --json; '
            'else '
            f'  mkdir -p {q_bkp} && '
            '  TS=$(date +%Y%m%d_%H%M%S) && '
            f'  OUT="{self.backup_dir}/openvpn-backup-$TS.tar.gz" && '
            f'  tar -czf "$OUT" -C "$(dirname {q_vol})" "$(basename {q_vol})" && '
            '  SHA=$(sha256sum "$OUT" | awk "{print \\$1}") && '
            '  echo "{\\"archive\\": \\"$OUT\\", \\"sha256\\": \\"$SHA\\"}"; '
            'fi'
        )
        results = self.ansible.run_remote_command(self.host, cmd, become=True)
        res = results.get(self.host) or (next(iter(results.values())) if results else None)
        if not res or not res.ok:
            err = res.stderr if res else f"No host matched {self.host}"
            raise RuntimeError(f"OpenVPN backup failed: {err}")
        return res.stdout

    def service_action(self, action: str) -> str:
        q_cname = shlex.quote(self.container_name)
        action_map = {
            "status": f'docker ps -a --filter "name=^/{self.container_name}$"',
            "restart": f"docker restart {q_cname}",
            "up": f"docker start {q_cname}",
            "down": f"docker stop {q_cname}",
            "logs": f"docker logs --tail 50 {q_cname}",
        }
        if action not in action_map:
            raise ValueError(f"Unsupported action '{action}'. Use: {', '.join(sorted(action_map))}")
        results = self.ansible.run_remote_command(self.host, action_map[action], become=True)
        res = results.get(self.host) or (next(iter(results.values())) if results else None)
        if not res or not res.ok:
            err = res.stderr if res else f"No host matched {self.host}"
            raise RuntimeError(f"OpenVPN service '{action}' failed: {err}")
        return res.stdout


class UserOrchestrator:
    """High-level coordinator across auth-server (LDAP+Kerberos), vpn-server, login-server, and SMTP."""

    def __init__(
        self,
        auth_manager: Optional[AuthManager] = None,
        vpn_manager: Optional[VpnManager] = None,
        ansible_client: Optional[AnsibleClient] = None,
        notifier: Optional[EmailNotifier] = None,
        login_host: str = "login-server",
    ) -> None:
        self.ansible = ansible_client or AnsibleClient()
        self.auth = auth_manager or AuthManager(ansible_client=self.ansible)
        self.vpn = vpn_manager or VpnManager(ansible_client=self.ansible)
        self.notifier = notifier
        self.login_host = login_host

    def list_users_360(self, fast: bool = False) -> List[ClusterUser360]:
        auth_users = self.auth.list_users(fast=fast)
        vpn_clients = self.vpn.list_clients()
        vpn_map = self.vpn.build_status_map(vpn_clients)

        by_uid: Dict[str, ClusterUser360] = {}
        for u in auth_users:
            by_uid[u.uid] = ClusterUser360(
                username=u.uid,
                full_name=u.cn,
                mail=u.mail,
                uid_number=u.uid_number,
                groups=u.groups,
                in_ldap=u.in_ldap,
                in_kerberos=u.in_kerberos,
                kerberos_locked=u.kerberos_locked,
                vpn_status=vpn_map.get(u.uid, "NOT_CREATED"),
            )

        for cname, st in vpn_map.items():
            if cname not in by_uid:
                by_uid[cname] = ClusterUser360(
                    username=cname,
                    in_ldap=False,
                    in_kerberos=False,
                    vpn_status=st,
                )

        return sorted(by_uid.values(), key=lambda r: r.username.lower())

    def audit(self, fast: bool = False) -> AuditReport:
        users = self.list_users_360(fast=fast)
        findings: List[AuditFinding] = []
        for u in users:
            if u.vpn_status == "VALID" and not u.in_ldap:
                findings.append(
                    AuditFinding(
                        username=u.username,
                        severity="HIGH",
                        code="VPN_VALID_NO_LDAP",
                        message="Has a VALID OpenVPN certificate but does not exist in OpenLDAP.",
                    )
                )
            if u.vpn_status == "VALID" and u.kerberos_locked:
                findings.append(
                    AuditFinding(
                        username=u.username,
                        severity="HIGH",
                        code="VPN_VALID_KRB_LOCKED",
                        message="Kerberos account is LOCKED but OpenVPN certificate is still VALID.",
                    )
                )
            if u.in_ldap and not u.in_kerberos:
                findings.append(
                    AuditFinding(
                        username=u.username,
                        severity="MEDIUM",
                        code="LDAP_WITHOUT_KERBEROS",
                        message="Exists in OpenLDAP but has no Kerberos principal (cannot authenticate).",
                    )
                )
            if u.in_kerberos and not u.in_ldap:
                findings.append(
                    AuditFinding(
                        username=u.username,
                        severity="MEDIUM",
                        code="KERBEROS_WITHOUT_LDAP",
                        message="Has a Kerberos principal but no OpenLDAP posixAccount entry.",
                    )
                )
            if u.in_ldap and u.in_kerberos and not u.kerberos_locked and u.vpn_status == "NOT_CREATED":
                findings.append(
                    AuditFinding(
                        username=u.username,
                        severity="INFO",
                        code="ACTIVE_WITHOUT_VPN",
                        message="Active cluster user without an OpenVPN certificate.",
                    )
                )
        return AuditReport(total_users=len(users), findings=findings)

    def onboard_user(
        self,
        username: str,
        first_name: str,
        last_name: str,
        mail: Optional[str] = None,
        group: str = "lps",
        extra_groups: Optional[List[str]] = None,
        shell: str = "/bin/bash",
        krb_password: Optional[str] = None,
        need_change: bool = True,
        with_vpn: bool = True,
        vpn_password: Optional[str] = None,
        vpn_nopass: bool = False,
        vpn_password_length: int = 16,
        ca_password: Optional[str] = None,
        output_dir: Optional[Path] = None,
        send_email: bool = False,
        split_email: bool = False,
        email_preview: bool = False,
        cc_addr: Optional[str] = None,
    ) -> OnboardingResult:
        uid = validate_username(username)
        if (send_email or email_preview) and not mail:
            raise ValueError("--mail is required when using --send-email or --email-preview.")

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = output_dir if output_dir is not None else Path(f"./onboarding-{uid}-{stamp}")
        out_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(out_dir, 0o700)

        auth_res = self.auth.create_user(
            username=uid,
            first_name=first_name,
            last_name=last_name,
            mail=mail,
            group=group,
            extra_groups=extra_groups,
            shell=shell,
            password=krb_password,
            need_change=need_change,
        )

        vpn_res: Optional[VpnCreateLocalResult] = None
        if with_vpn:
            vpn_res = self.vpn.create_client(
                username=uid,
                output_dir=out_dir,
                password=vpn_password,
                random_password=(vpn_password is None and not vpn_nopass),
                password_length=vpn_password_length,
                nopass=vpn_nopass,
                ca_password=ca_password,
            )

        full_name = auth_res.get("cn") or f"{first_name} {last_name}".strip()
        krb_pw = auth_res.get("temporary_password")

        email_res: Optional[EmailDeliveryResult] = None
        if send_email or email_preview:
            notifier = self.notifier or EmailNotifier(
                config=SmtpConfig.from_env(prompt_password=(send_email and not email_preview))
            )
            email_res = notifier.send_onboarding(
                username=uid,
                full_name=full_name,
                to_addr=mail or "",
                krb_temp_password=krb_pw,
                vpn_password=vpn_res.vpn_password if vpn_res else None,
                ovpn_path=Path(vpn_res.ovpn_local_path) if vpn_res else None,
                split_email=split_email,
                cc_addr=cc_addr,
                preview_dir=out_dir if email_preview else None,
            )

        csv_path = out_dir / "credentials.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["username", "full_name", "mail", "uid_number", "krb_temp_password", "vpn_password", "ovpn_file"])
            writer.writerow([
                uid,
                full_name,
                mail or "",
                auth_res.get("uid_number", ""),
                krb_pw or "",
                (vpn_res.vpn_password or "") if vpn_res else "",
                vpn_res.ovpn_local_path if vpn_res else "",
            ])
        os.chmod(csv_path, 0o600)

        result = OnboardingResult(
            username=uid,
            full_name=full_name,
            mail=mail,
            uid_number=int(auth_res.get("uid_number", 0)),
            gid_number=int(auth_res.get("gid_number", 0)),
            primary_group=auth_res.get("primary_group", group),
            kerberos_temp_password=krb_pw,
            need_change=need_change,
            vpn_created=vpn_res is not None,
            vpn_password=vpn_res.vpn_password if vpn_res else None,
            ovpn_local_path=vpn_res.ovpn_local_path if vpn_res else None,
            credentials_csv=str(csv_path.resolve()),
            email_result=email_res,
        )

        json_path = out_dir / "credentials.json"
        result.credentials_json = str(json_path.resolve())
        json_path.write_text(_model_json(result) + "\n", encoding="utf-8")
        os.chmod(json_path, 0o600)
        return result

    def offboard_user(
        self,
        username: str,
        delete_account: bool = False,
        revoke_vpn: bool = True,
        clear_2fa: bool = False,
        ca_password: Optional[str] = None,
    ) -> OffboardingResult:
        uid = validate_username(username)
        out = OffboardingResult(username=uid)

        if revoke_vpn:
            try:
                clients = self.vpn.list_clients()
                st_map = self.vpn.build_status_map(clients)
                if st_map.get(uid) == "VALID":
                    self.vpn.revoke_client(uid, remove=True, ca_password=ca_password)
                    out.vpn_revoked = True
                else:
                    out.vpn_note = f"No VALID OpenVPN cert found (status={st_map.get(uid, 'NOT_CREATED')})"
            except Exception as exc:
                out.vpn_note = f"VPN revoke error: {exc}"

        if delete_account:
            self.auth.delete_user(uid)
            out.account_deleted = True
        else:
            self.auth.lock_user(uid)
            out.kerberos_locked = True

        if clear_2fa:
            res_map = self.ansible.run_remote_command(
                self.login_host,
                f"rm -f /mnt/market_place/security/2fa/{shlex.quote(uid)} /mnt/market_place/security/2fa/{shlex.quote(uid)}.google_authenticator",
                become=True,
                quiet=True,
            )
            res = res_map.get(self.login_host) or (next(iter(res_map.values())) if res_map else None)
            out.twofa_cleared = bool(res and res.ok)

        return out
