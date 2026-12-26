from __future__ import annotations

import os
import re
import time
from typing import Any, Dict, Optional
from loguru import logger
from proxmoxer import ProxmoxAPI
from proxmoxer.core import ResourceException

from datacenter import get_cluster_config, get_host_path, get_master_key


class ProxmoxClient:
    """
    Singleton wrapper for ProxmoxAPI with automatic node resolution,
    authentication handling (user and password/ticket), and UPID task tracking.
    """
    _instances: Dict[str, ProxmoxClient] = {}

    def __init__(self, host: str, user: Optional[str] = None, password: Optional[str] = None):
        self.host = host
        self.user = user or os.environ.get("PROXMOX_USER", "root@pam")
        self.password = password or os.environ.get("PROXMOX_PASSWORD") or get_master_key()
        self.verify_ssl = os.environ.get("PROXMOX_VERIFY_SSL", "False").lower() in ("true", "1")
        self._api: Optional[ProxmoxAPI] = None

    @property
    def api(self) -> ProxmoxAPI:
        """Lazily initialize ProxmoxAPI on first actual API call."""
        if self._api is None:
            self._api = ProxmoxAPI(
                self.host,
                user=self.user,
                password=self.password,
                verify_ssl=self.verify_ssl,
                timeout=30,
            )
        return self._api

    @classmethod
    def resolve_node_ip(cls, node_name: str) -> Optional[str]:
        """
        Resolve a Proxmox physical node name (e.g. 'caloba-v13') to its IP address
        from the Ansible inventory (data/hosts) or cluster.json, avoiding cross-node
        pveproxy TLS forwarding errors (HTTP 596).
        """
        try:
            host_file = get_host_path()
            if os.path.isfile(host_file):
                pattern = re.compile(rf"^\s*{re.escape(node_name)}\s+.*ansible_host=([^\s]+)")
                with open(host_file, "r") as f:
                    for line in f:
                        stripped = line.strip()
                        if not stripped or stripped.startswith("#"):
                            continue
                        m = pattern.match(line)
                        if m:
                            return m.group(1)
        except Exception as e:
            logger.debug(f"Could not resolve node '{node_name}' from hosts file: {e}")

        try:
            config = get_cluster_config()
            for cluster_info in config.get("cluster", {}).values():
                if cluster_info.get("host") == node_name and cluster_info.get("ip_address"):
                    return cluster_info["ip_address"]
        except Exception as e:
            logger.debug(f"Could not resolve node '{node_name}' from cluster.json: {e}")

        return None

    @classmethod
    def get_client(cls, host: Optional[str] = None) -> ProxmoxClient:
        """
        Return or instantiate a ProxmoxClient for the specified host or default master.
        """
        if host is None:
            config = get_cluster_config()
            # Default to master host of gpu cluster or first cluster
            first_cluster = next(iter(config.get("cluster", {}).values()), {})
            host = first_cluster.get("ip_address", "10.1.1.101")

        if host not in cls._instances:
            cls._instances[host] = cls(host=host)
        return cls._instances[host]

    def wait_for_task(self, node: str, upid: str, timeout: int = 300, poll_interval: float = 1.5) -> bool:
        """
        Block and poll a Proxmox background task (UPID) until completion.

        Args:
            node: Node where task is executing (e.g., 'caloba-v13').
            upid: Task identifier returned by Proxmox API.
            timeout: Maximum seconds to wait.
            poll_interval: Interval in seconds between status polls.

        Returns:
            bool: True if task status ended with 'OK', False on error or timeout.
        """
        start_time = time.time()
        while time.time() - start_time < timeout:
            try:
                task = self.api.nodes(node).tasks(upid).status.get()
                status = task.get("status")
                if status == "stopped":
                    exit_status = task.get("exitstatus", "")
                    if exit_status == "OK":
                        logger.debug(f"Task {upid} finished successfully.")
                        return True
                    else:
                        logger.error(f"Task {upid} failed with status: {exit_status}")
                        return False
            except Exception as e:
                logger.warning(f"Error checking UPID {upid}: {e}")
            time.sleep(poll_interval)
        logger.error(f"Task {upid} timed out after {timeout} seconds.")
        return False
