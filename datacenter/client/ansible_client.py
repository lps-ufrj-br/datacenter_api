from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
import ansible_runner
from loguru import logger
from pydantic import BaseModel
from rich.console import Console

from datacenter import get_cluster_config, get_master_key, get_host_path, get_playbook_path


class RemoteCommandResult(BaseModel):
    """Structured execution result captured per host from Ansible Runner."""

    host: str
    rc: int
    stdout: str = ""
    stderr: str = ""
    unreachable: bool = False

    @property
    def ok(self) -> bool:
        return not self.unreachable and self.rc == 0


class Command:
    """
    Shell command builder and chain executor for remote operations via Ansible.
    Chains successive commands using the `+` operator, grouping them with `&&`.
    """

    def __init__(self, description: str) -> None:
        self.description: str = description
        self.command: List[str] = []

    def __add__(self, command: str) -> Command:
        self.command.append(command)
        return self

    def __call__(self) -> str:
        return " && ".join(self.command) if self.command else self.description

    def __str__(self) -> str:
        return self.__call__()


class AnsibleClient:
    """
    Unified programmatic interface for Ansible automation using ansible-runner.
    Replaces subprocess CLI calls, managing in-memory variables and structured logging.
    """

    def __init__(
        self,
        host_path: Optional[str] = None,
        playbook_dir: Optional[str] = None,
        verbose: bool = False,
    ):
        self.config = get_cluster_config()
        self.host_path = host_path or get_host_path()
        self.playbook_dir = playbook_dir or get_playbook_path()
        self.verbose = verbose
        self.console = Console()

    def _event_handler(self, event_data: Dict[str, Any]) -> bool:
        """Callback to format Ansible Runner events into real-time loguru output."""
        event = event_data.get("event")
        ed = event_data.get("event_data", {}) or {}
        host = ed.get("host", "unknown")
        task = ed.get("task", "")
        res = ed.get("res", {}) or {}

        if event == "runner_on_unreachable":
            msg = str(res.get("msg") or "Host unreachable").strip().splitlines()[0]
            logger.warning(f"[Ansible] UNREACHABLE {host}: {msg}")
        elif event == "runner_on_failed":
            msg = res.get("stderr") or res.get("msg") or res.get("stdout") or "Task failed"
            logger.error(f"[Ansible] FAILED {host} ({task}): {msg}")
        elif event == "runner_on_ok":
            if self.verbose or (task and task != "Gathering Facts"):
                logger.success(f"[Ansible] OK {host}: {task}")
        return True

    @staticmethod
    def _build_env_vars(master_key: str) -> Dict[str, str]:
        """Build Ansible runtime environment variables with fast parallel defaults (overridable via env)."""
        return {
            "ANSIBLE_HOST_KEY_CHECKING": os.environ.get("ANSIBLE_HOST_KEY_CHECKING", "False"),
            "ANSIBLE_FORKS": os.environ.get("ANSIBLE_FORKS", "30"),
            "ANSIBLE_SSH_RETRIES": os.environ.get("ANSIBLE_SSH_RETRIES", "1"),
            "ANSIBLE_TIMEOUT": os.environ.get("ANSIBLE_TIMEOUT", "10"),
            "ANSIBLE_SSH_COMMON_ARGS": os.environ.get(
                "ANSIBLE_SSH_COMMON_ARGS",
                "-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null",
            ),
            "CLUSTER_MASTER_KEY": master_key,
        }

    def run_playbook(
        self,
        script: str,
        hosts: str,
        extravars: Optional[Dict[str, Any]] = None,
        dry_run: bool = False,
    ) -> bool:
        """
        Execute an Ansible Playbook programmatically via ansible-runner.

        Args:
            script: Name of playbook file (e.g. 'reboot.yaml').
            hosts: Target hosts or host group.
            extravars: Extra variables dictionary passed to the playbook.
            dry_run: If True, execute in check mode.

        Returns:
            bool: True if playbook execution was successful.
        """
        master_key = get_master_key()
        vars_dict = extravars.copy() if extravars else {}
        vars_dict.update({
            "target_hosts": hosts,
            "master_key": master_key,
            "ansible_password": master_key,
            "ansible_ssh_pass": master_key,
            "ansible_become_pass": master_key,
        })

        env_vars = self._build_env_vars(master_key)

        if dry_run:
            logger.info(f"[DRY-RUN] Would run playbook '{script}' on hosts '{hosts}' with vars: {vars_dict}")
            return True

        playbook_file = os.path.join(self.playbook_dir, script)
        logger.info(f"Running playbook '{script}' on '{hosts}'...")

        r = ansible_runner.run(
            playbook=playbook_file,
            inventory=self.host_path,
            extravars=vars_dict,
            envvars=env_vars,
            quiet=not self.verbose,
            event_handler=self._event_handler,
        )
        if r.status != "successful":
            return False

        stats = getattr(r, "stats", None)
        if isinstance(stats, dict):
            matched_hosts = set()
            for bucket in ("processed", "ok", "changed", "skipped", "ignored", "rescued"):
                bucket_val = stats.get(bucket)
                if isinstance(bucket_val, dict):
                    matched_hosts.update(bucket_val.keys())
            if not matched_hosts:
                logger.error(f"Playbook '{script}' matched no hosts for target '{hosts}'.")
                return False

        return True

    def run_shell(
        self,
        hosts: str,
        command: Union[str, Command],
        dry_run: bool = False,
    ) -> bool:
        """
        Execute a raw shell command or Command chain via shell.yaml using ansible-runner.
        """
        cmd_str = command() if callable(command) else str(command)
        desc = getattr(command, "description", f"Execute: {cmd_str[:40]}...")
        return self.run_playbook(
            script="shell.yaml",
            hosts=hosts,
            extravars={"command": cmd_str, "description": desc},
            dry_run=dry_run,
        )

    def run_remote_command(
        self,
        hosts: str,
        command: str,
        become: bool = True,
        env: Optional[Dict[str, str]] = None,
        quiet: bool = True,
    ) -> Dict[str, RemoteCommandResult]:
        """
        Execute a command via remote_cmd.yaml and return structured stdout/stderr/rc per host.
        """
        master_key = get_master_key()
        vars_dict: Dict[str, Any] = {
            "target_hosts": hosts,
            "command": command,
            "use_become": become,
            "remote_env": env or {},
            "master_key": master_key,
            "ansible_password": master_key,
            "ansible_ssh_pass": master_key,
            "ansible_become_pass": master_key,
        }
        env_vars = self._build_env_vars(master_key)

        results: Dict[str, RemoteCommandResult] = {}

        def _capture_handler(event_data: Dict[str, Any]) -> bool:
            ev = event_data.get("event")
            ed = event_data.get("event_data", {}) or {}
            host = ed.get("host")
            if not host:
                return True
            if ev == "runner_on_unreachable":
                res = ed.get("res", {}) or {}
                results[host] = RemoteCommandResult(
                    host=host,
                    rc=255,
                    stderr=str(res.get("msg", "Host unreachable")),
                    unreachable=True,
                )
            elif ev in ("runner_on_ok", "runner_on_failed"):
                task = ed.get("task", "")
                if task == "Run remote command":
                    res = ed.get("res", {}) or {}
                    results[host] = RemoteCommandResult(
                        host=host,
                        rc=int(res.get("rc", 0 if ev == "runner_on_ok" else 1)),
                        stdout=str(res.get("stdout", "")),
                        stderr=str(res.get("stderr", "") or res.get("msg", "")),
                        unreachable=False,
                    )
            return True

        playbook_file = os.path.join(self.playbook_dir, "remote_cmd.yaml")
        ansible_runner.run(
            playbook=playbook_file,
            inventory=self.host_path,
            extravars=vars_dict,
            envvars=env_vars,
            quiet=quiet and not self.verbose,
            event_handler=_capture_handler,
        )
        return results

    def run_remote_json(
        self,
        host: str,
        command: str,
        become: bool = True,
        env: Optional[Dict[str, str]] = None,
    ) -> Any:
        """
        Execute a remote command expected to print JSON on a single host and parse it.
        """
        results = self.run_remote_command(hosts=host, command=command, become=become, env=env, quiet=True)
        if not results:
            raise RuntimeError(f"No host matched '{host}' in Ansible inventory ({self.host_path}).")

        res = results.get(host) or next(iter(results.values()))
        if not res.ok:
            detail = res.stderr.strip() or res.stdout.strip() or f"exit code {res.rc}"
            raise RuntimeError(f"Remote command failed on '{res.host}' (rc={res.rc}): {detail}")

        raw = res.stdout.strip()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            # Tolerate leading non-JSON lines if a wrapper printed notices before JSON payload
            idx = raw.find("{")
            if idx != -1:
                return json.loads(raw[idx:])
            idx_arr = raw.find("[")
            if idx_arr != -1:
                return json.loads(raw[idx_arr:])
            raise RuntimeError(f"Expected JSON from '{res.host}', got:\n{raw[:400]}")

    def fetch_file(
        self,
        host: str,
        remote_path: str,
        local_path: Union[str, Path],
        become: bool = True,
        remove_remote: bool = False,
        chmod_mode: int = 0o600,
    ) -> Path:
        """Download a single file from a remote host via fetch_file.yaml and apply permissions."""
        dest = Path(local_path).resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        ok = self.run_playbook(
            script="fetch_file.yaml",
            hosts=host,
            extravars={
                "remote_path": remote_path,
                "local_path": str(dest),
                "use_become": become,
                "remove_remote": remove_remote,
            },
        )
        if not ok or not dest.is_file():
            raise RuntimeError(f"Failed to fetch '{remote_path}' from '{host}' to '{dest}'.")
        os.chmod(dest, chmod_mode)
        return dest


# Backward compatibility alias
RunnerClient = AnsibleClient
