from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from datacenter.notify.mailer import EmailDeliveryResult


class LdapGroupRecord(BaseModel):
    cn: str
    gid_number: Optional[int] = None
    members: List[str] = Field(default_factory=list)


class AuthUserRecord(BaseModel):
    uid: str
    dn: Optional[str] = None
    cn: str = ""
    given_name: str = ""
    sn: str = ""
    mail: Optional[str] = None
    uid_number: Optional[int] = None
    gid_number: Optional[int] = None
    primary_group: Optional[str] = None
    groups: List[str] = Field(default_factory=list)
    home_directory: Optional[str] = None
    login_shell: Optional[str] = None
    in_ldap: bool = False
    in_kerberos: bool = False
    kerberos_principal: Optional[str] = None
    kerberos_locked: bool = False


class VpnClientRecord(BaseModel):
    name: str
    begin: str = ""
    end: str = ""
    status: str = "UNKNOWN"


class ClusterUser360(BaseModel):
    username: str
    full_name: str = ""
    mail: Optional[str] = None
    uid_number: Optional[int] = None
    groups: List[str] = Field(default_factory=list)
    in_ldap: bool = False
    in_kerberos: bool = False
    kerberos_locked: bool = False
    vpn_status: str = "NOT_CREATED"


class VpnCreateLocalResult(BaseModel):
    username: str
    password_protected: bool
    vpn_password: Optional[str] = None
    ovpn_local_path: str
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class VpnSyncLocalSummary(BaseModel):
    generated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    output_dir: str
    dry_run: bool = False
    created_count: int = 0
    skipped_count: int = 0
    failed_count: int = 0
    entries: List[Dict[str, Any]] = Field(default_factory=list)
    csv_path: Optional[str] = None
    json_path: Optional[str] = None


class OnboardingResult(BaseModel):
    username: str
    full_name: str
    mail: Optional[str] = None
    uid_number: int = 0
    gid_number: int = 0
    primary_group: str = "lps"
    kerberos_temp_password: Optional[str] = None
    need_change: bool = True
    vpn_created: bool = False
    vpn_password: Optional[str] = None
    ovpn_local_path: Optional[str] = None
    credentials_csv: Optional[str] = None
    credentials_json: Optional[str] = None
    email_result: Optional[EmailDeliveryResult] = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class OffboardingResult(BaseModel):
    username: str
    vpn_revoked: bool = False
    vpn_note: Optional[str] = None
    kerberos_locked: bool = False
    account_deleted: bool = False
    twofa_cleared: bool = False
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class AuditFinding(BaseModel):
    username: str
    severity: str  # HIGH, MEDIUM, INFO
    code: str
    message: str


class AuditReport(BaseModel):
    generated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    total_users: int = 0
    findings: List[AuditFinding] = Field(default_factory=list)
