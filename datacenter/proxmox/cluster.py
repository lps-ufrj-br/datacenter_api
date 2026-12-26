__all__ = ["Cluster"]

from time import sleep
from typing import Dict, List, Optional, Any
from loguru import logger

from datacenter.client.proxmox_client import ProxmoxClient
from datacenter.client.ansible_client import AnsibleClient, Command
from datacenter.parsers.cluster_config import parse_cluster_config, parse_all_storages, ClusterConfig, StorageConfig
from datacenter import get_cluster_config, get_master_key


class Cluster:
    """
    Proxmox VE cluster infrastructure manager and Ansible automation orchestrator
    using native Proxmox REST API and AnsibleClient.
    """

    def __init__(
        self,
        cluster_name: str,
        dry_run: bool = False,
        verbose: bool = False,
    ) -> None:
        self.cluster_name: str = cluster_name
        self.dry_run: bool = dry_run
        self.verbose: bool = verbose
        self.cluster_config: Dict[str, Any] = get_cluster_config()
        
        # Parsed typed configuration
        self.config: ClusterConfig = parse_cluster_config(cluster_name, self.cluster_config)
        self.pve_client = ProxmoxClient.get_client(host=self.config.ip_address)
        self.ansible = AnsibleClient(verbose=verbose)

    @property
    def api(self):
        """Access underlying ProxmoxAPI instance."""
        return self.pve_client.api

    def storages(self) -> List[StorageConfig]:
        """Return the list of NFS storages configured for the cluster."""
        return parse_all_storages(self.cluster_config)

    def ping(self) -> None:
        """Test Ansible ping connectivity to all physical nodes in the cluster."""
        logger.info(f"Pinging cluster {self.cluster_name} nodes...")
        self.ansible.run_playbook("ping.yaml", self.cluster_name, dry_run=self.dry_run)

    def run_shell_on_all(self, command: Command) -> bool:
        """Execute a sequence of shell commands on all nodes in the cluster."""
        return self.ansible.run_shell(self.cluster_name, command, dry_run=self.dry_run)

    def run_script_on_all(self, script_name: str, params: Optional[Dict[str, Any]] = None) -> bool:
        """Execute an Ansible playbook on all nodes belonging to the cluster."""
        return self.ansible.run_playbook(script_name, self.cluster_name, params or {}, dry_run=self.dry_run)

    def run_shell_on_master_host(self, command: Command) -> bool:
        """Execute a sequence of shell commands exclusively on the cluster master host."""
        cluster_master_host: str = self.config.host
        return self.ansible.run_shell(cluster_master_host, command, dry_run=self.dry_run)

    #
    # Low-level cluster operations
    #

    def reset(self) -> bool:
        """Reset the Proxmox cluster state (corosync and pve-cluster) across all nodes."""
        logger.info(f"Resetting cluster state for '{self.cluster_name}'...")
        command = Command("reset nodes...")
        command += "systemctl stop pve-cluster corosync"
        command += "pmxcfs -l"
        command += "rm -rf /etc/corosync/*"
        command += "rm -rf /etc/pve/corosync.conf"
        command += "killall pmxcfs"
        command += "systemctl start pve-cluster"
        command += "rm -rf /etc/pve/nodes/*"
        return self.run_shell_on_all(command)

    def reboot(self) -> bool:
        """Reboot all physical nodes in the cluster using the reboot.yaml playbook."""
        logger.info(f"Rebooting all physical nodes in cluster '{self.cluster_name}'...")
        return self.run_script_on_all("reboot.yaml")

    def create_cluster(self) -> bool:
        """Initialize the Proxmox cluster definition on the master host (`pvecm create`)."""
        cluster_master_host: str = self.config.host
        logger.info(f"Creating cluster '{self.cluster_name}' on master host '{cluster_master_host}'...")
        command = Command("create cluster...")
        command += f"pvecm create {self.cluster_name} --votes 1"
        return self.run_shell_on_master_host(command)

    def create_nodes(self) -> bool:
        """Join member nodes to the Proxmox cluster via the add_node.yaml playbook."""
        logger.info(f"Adding member nodes to cluster '{self.cluster_name}'...")
        ip_address: str = self.config.ip_address
        params: Dict[str, str] = {
            "ip_address": f"'{ip_address}'",
            "master_key": f"'{get_master_key()}'",
        }
        return self.run_script_on_all("add_node.yaml", params)

    def create_storage(self, storage: StorageConfig) -> bool:
        """Attach an NFS storage to the Proxmox cluster on the master host via API or shell."""
        storage_name = storage.name
        ip_address = storage.server
        path = storage.path
        logger.info(f"Adding NFS storage '{storage_name}' ({ip_address}:{path}) to cluster '{self.cluster_name}'...")

        if self.dry_run:
            logger.info(f"[DRY-RUN] Would attach storage {storage_name}")
            return True

        try:
            self.api.storage.post(
                storage=storage_name,
                type="nfs",
                server=ip_address,
                export=path,
                content="iso,backup,images",
            )
            return True
        except Exception as e:
            logger.warning(f"Could not add storage via REST API ({e}), falling back to pvesm CLI...")
            command = Command("add storages...")
            command += f"pvesm add nfs {storage_name} --server {ip_address} --export {path} --content iso,backup,images"
            return self.run_shell_on_master_host(command)

    def configure_nodes(self) -> bool:
        """
        Configure all physical Proxmox nodes via the hostnode provisioner and reboot.
        Uses configure_node.yaml playbook which invokes hostnode install.sh.
        """
        logger.info(f"Configuring physical nodes in cluster '{self.cluster_name}' via hostnode...")
        ok = self.run_script_on_all("configure_node.yaml")
        if not ok:
            logger.error("Failed to configure physical nodes with hostnode.")
            return False
        return True

    #
    # High-level cluster operations
    #

    def destroy(self) -> bool:
        """Destroy the Proxmox cluster by resetting corosync configurations and rebooting nodes."""
        ok_reset = self.reset()
        ok_reboot = self.reboot()
        return ok_reset and ok_reboot

    def create(self) -> bool:
        """Orchestrate complete cluster creation in 5 steps."""
        logger.info(f"[Step 1/5] Resetting all nodes in cluster '{self.cluster_name}'...")
        if not self.reset():
            logger.error("[Step 1] Failed to reset nodes.")
            return False

        logger.info(f"[Step 2/5] Rebooting all nodes in cluster '{self.cluster_name}'...")
        if not self.reboot():
            logger.error("[Step 2] Failed to reboot nodes.")
            return False

        sleep(30)
        logger.info(f"[Step 3/5] Initializing cluster '{self.cluster_name}' on master host...")
        if not self.create_cluster():
            logger.error(f"[Step 3] Failed to create cluster '{self.cluster_name}'.")
            return False

        sleep(10)
        logger.info(f"[Step 4/5] Joining member nodes into cluster '{self.cluster_name}'...")
        if not self.create_nodes():
            logger.error(f"[Step 4] Failed to join nodes into cluster '{self.cluster_name}'.")
            return False

        sleep(5)
        logger.info(f"[Step 5/5] Provisioning physical hosts via hostnode in cluster '{self.cluster_name}'...")
        if not self.configure_nodes():
            logger.error(f"[Step 5] Failed to configure physical nodes.")
            return False

        logger.info(f"[SUCCESS] Cluster '{self.cluster_name}' created and configured successfully!")
        return True
