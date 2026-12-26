__all__ = ["VM"]

from time import sleep
from typing import Optional, Any, Dict
from loguru import logger

from datacenter.client.proxmox_client import ProxmoxClient
from datacenter.client.ansible_client import AnsibleClient, Command
from datacenter.parsers.vm_config import parse_vm_config, VMConfig
from datacenter import get_cluster_config, get_worknode_base_ip, get_worknode_base_host


class VM:
    """
    Lifecycle and hardware configuration manager for Proxmox VE Virtual Machines (VMs)
    via native Proxmox REST API (proxmoxer) with fallback to guest automation (AnsibleClient).
    """

    def __init__(
        self,
        vm_name: str,
        dry_run: bool = False,
        verbose: bool = False,
        base_ip: Optional[str] = None,
        base_host: Optional[str] = None,
    ) -> None:
        self.vm_name: str = vm_name
        self.dry_run: bool = dry_run
        self.verbose: bool = verbose
        self.cluster_config: Dict[str, Any] = get_cluster_config()
        self.vm_init_name: str = base_host or get_worknode_base_host() or self.cluster_config["images"].get("hostname", "slurm-node")
        self.base_ip: str = base_ip or get_worknode_base_ip()
        
        # Parsed typed configuration
        self.config: VMConfig = parse_vm_config(vm_name, self.cluster_config)
        node_ip = ProxmoxClient.resolve_node_ip(self.config.host)
        self.pve_client = ProxmoxClient.get_client(host=node_ip)
        self.ansible = AnsibleClient(verbose=verbose)

    @property
    def api(self):
        """Access underlying ProxmoxAPI instance."""
        return self.pve_client.api

    @property
    def host_node(self) -> str:
        """Return the physical Proxmox node hosting this VM."""
        return self.config.host

    @property
    def vmid(self) -> int:
        """Return numeric VMID."""
        return self.config.vmid

    def image(self) -> str:
        """Return the absolute file path to the base image used to restore the VM."""
        return self.cluster_config["images"]["paths"][self.config.image]

    #
    # Real-Time Live Status Query
    #
    def get_live_status(self) -> Dict[str, Any]:
        """
        Query current execution metrics directly from the Proxmox hypervisor.
        Returns dict with status (RUNNING/STOPPED), cpu usage (%), memory (MB), uptime (s).
        """
        try:
            current = self.api.nodes(self.host_node).qemu(self.vmid).status.current.get()
            return {
                "status": current.get("status", "unknown").upper(),
                "cpu": round(current.get("cpu", 0.0) * 100, 2),
                "memory_used_mb": int(current.get("mem", 0) / (1024 * 1024)),
                "memory_max_mb": int(current.get("maxmem", 0) / (1024 * 1024)),
                "uptime": current.get("uptime", 0),
                "pid": current.get("pid", None),
            }
        except Exception as e:
            logger.warning(f"Could not retrieve live status for {self.vm_name} ({self.vmid}): {e}")
            return {
                "status": "UNREACHABLE",
                "cpu": 0.0,
                "memory_used_mb": 0,
                "memory_max_mb": 0,
                "uptime": 0,
                "error": str(e),
            }

    #
    # Connectivity & Shell Execution
    #
    def ping(self) -> None:
        """Test ping connectivity to the VM using Ansible Runner."""
        logger.info(f"Pinging VM {self.vm_name}...")
        self.ansible.run_playbook("ping.yaml", self.vm_name, dry_run=self.dry_run)

    def run_shell_on_vm(self, command: Command) -> bool:
        """Execute shell commands directly inside the VM guest OS."""
        return self.ansible.run_shell(self.vm_name, command, dry_run=self.dry_run)

    def run_shell_on_host(self, command: Command) -> bool:
        """Execute shell commands on the physical Proxmox host."""
        return self.ansible.run_shell(self.host_node, command, dry_run=self.dry_run)

    #
    # Lifecycle Operations via Proxmox REST API
    #
    def start(self) -> bool:
        """Start the virtual machine on the Proxmox host via ProxmoxAPI."""
        if self.dry_run:
            logger.info(f"[DRY-RUN] Would start VM {self.vm_name} ({self.vmid}) on {self.host_node}")
            return True

        logger.info(f"Starting VM {self.vm_name} ({self.vmid}) on {self.host_node}...")
        try:
            upid = self.api.nodes(self.host_node).qemu(self.vmid).status.start.post()
            return self.pve_client.wait_for_task(self.host_node, upid)
        except Exception as e:
            logger.error(f"Failed to start VM {self.vm_name}: {e}")
            return self.run_shell_on_host(Command(f"qm start {self.vmid}"))

    def stop(self) -> bool:
        """Forcefully stop the virtual machine via ProxmoxAPI."""
        if self.dry_run:
            logger.info(f"[DRY-RUN] Would stop VM {self.vm_name} ({self.vmid}) on {self.host_node}")
            return True

        logger.info(f"Stopping VM {self.vm_name} ({self.vmid}) on {self.host_node}...")
        try:
            upid = self.api.nodes(self.host_node).qemu(self.vmid).status.stop.post()
            return self.pve_client.wait_for_task(self.host_node, upid)
        except Exception as e:
            logger.error(f"Failed to stop VM {self.vm_name}: {e}")
            return self.run_shell_on_host(Command(f"qm stop {self.vmid}"))

    def reboot(self) -> bool:
        """Reboot the virtual machine via reset or stop/start."""
        if self.dry_run:
            logger.info(f"[DRY-RUN] Would reboot VM {self.vm_name} ({self.vmid})")
            return True

        logger.info(f"Rebooting VM {self.vm_name} ({self.vmid})...")
        try:
            upid = self.api.nodes(self.host_node).qemu(self.vmid).status.reset.post()
            return self.pve_client.wait_for_task(self.host_node, upid)
        except Exception as e:
            logger.warning(f"Reset failed, falling back to stop & start for {self.vm_name}: {e}")
            return self.stop() and self.start()

    def snapshot(self, name: str) -> bool:
        """Create a disk snapshot of the virtual machine."""
        if self.dry_run:
            logger.info(f"[DRY-RUN] Would snapshot VM {self.vm_name} with name '{name}'")
            return True

        logger.info(f"Creating snapshot '{name}' for VM {self.vm_name} ({self.vmid})...")
        try:
            upid = self.api.nodes(self.host_node).qemu(self.vmid).snapshot.post(snapname=name, vmstate=0)
            return self.pve_client.wait_for_task(self.host_node, upid)
        except Exception as e:
            logger.error(f"Failed to create snapshot '{name}' on {self.vm_name}: {e}")
            return self.run_shell_on_host(Command(f"qm snapshot {self.vmid} {name} --vmstate 0"))

    def delete_snapshot(self, name: str) -> bool:
        """Delete a snapshot from the virtual machine."""
        if self.dry_run:
            logger.info(f"[DRY-RUN] Would delete snapshot '{name}' from VM {self.vm_name}")
            return True

        logger.info(f"Deleting snapshot '{name}' from VM {self.vm_name} ({self.vmid})...")
        try:
            upid = self.api.nodes(self.host_node).qemu(self.vmid).snapshot(name).delete()
            return self.pve_client.wait_for_task(self.host_node, upid)
        except Exception as e:
            logger.error(f"Failed to delete snapshot '{name}' on {self.vm_name}: {e}")
            return self.run_shell_on_host(Command(f"qm delsnapshot {self.vmid} {name}"))

    def set_options(
        self,
        on_boot: Optional[bool] = None,
        sockets: Optional[int] = None,
        cores: Optional[int] = None,
        memory_mb: Optional[int] = None,
        cpu: Optional[str] = None,
        balloon: Optional[int] = None,
        set_device_from_config: bool = False,
        remove_unused_disks: bool = False,
    ) -> bool:
        """Update hardware and runtime options for the VM atomically via Proxmox REST API."""
        payload: Dict[str, Any] = {}
        if on_boot is not None:
            payload["onboot"] = 1 if on_boot else 0
        if sockets is not None:
            payload["sockets"] = sockets
        if cores is not None:
            payload["cores"] = cores
        if memory_mb is not None:
            payload["memory"] = memory_mb
        if cpu is not None:
            payload["cpu"] = cpu
        if balloon is not None:
            payload["balloon"] = balloon

        if set_device_from_config:
            device = self.config.pci
            if device:
                payload["hostpci0"] = f"{device},pcie=1,rombar=1,x-vga=0"

        if remove_unused_disks:
            payload["delete"] = "unused0"

        if not payload:
            logger.debug(f"No options to set for VM {self.vm_name}")
            return True

        if self.dry_run:
            logger.info(f"[DRY-RUN] Would update options for {self.vm_name}: {payload}")
            return True

        logger.info(f"Updating hardware options for VM {self.vm_name} ({self.vmid}): {payload}...")
        try:
            self.api.nodes(self.host_node).qemu(self.vmid).config.post(**payload)
            return True
        except Exception as e:
            logger.error(f"Failed to update options for {self.vm_name}: {e}")
            cmd = Command("qm set options")
            for k, v in payload.items():
                if k == "delete":
                    cmd += f"qm set {self.vmid} --delete {v}"
                else:
                    cmd += f"qm set {self.vmid} --{k} {v}"
            return self.run_shell_on_host(cmd)

    def destroy(self) -> bool:
        """Stop and permanently destroy the VM."""
        if self.dry_run:
            logger.info(f"[DRY-RUN] Would destroy VM {self.vm_name} ({self.vmid})")
            return True

        logger.info(f"Destroying VM {self.vm_name} ({self.vmid})...")
        try:
            self.stop()
            upid = self.api.nodes(self.host_node).qemu(self.vmid).delete(
                **{"purge": 1, "destroy-unreferenced-disks": 1}
            )
            return self.pve_client.wait_for_task(self.host_node, upid)
        except Exception as e:
            logger.error(f"Failed to destroy VM {self.vm_name} via API: {e}")
            return self.run_shell_on_host(Command(f"qm stop {self.vmid} && qm destroy {self.vmid} --destroy-unreferenced-disks"))

    def restore(self) -> bool:
        """Restore the VM from the base image via qmrestore on the host."""
        image = self.image()
        vmid = self.vmid
        sockets = self.config.sockets
        cores = self.config.cores
        memory_mb = self.config.memory_mb
        storage = self.config.storage
        vm_name = self.config.name

        command = Command("restore vm...")
        command += f"qmrestore {image} {vmid} --storage {storage} --unique --force"
        command += f"qm set {vmid} --name {vm_name} --sockets {sockets} --cores {cores} --memory {memory_mb} --cpu host --balloon 0"
        command += f"qm start {vmid}"
        command += f"qm set {vmid} --delete unused0 2>/dev/null || true"
        return self.run_shell_on_host(command)

    def configure_network(self) -> bool:
        """Configure static IP and hostname on the VM via restricted setnode utility."""
        ip_address = self.config.ip_address
        command = Command(f"configure network on vm {self.vm_name} via setnode...")
        command += f"if command -v /usr/local/sbin/setnode >/dev/null 2>&1; then /usr/local/sbin/setnode {self.vm_name} {ip_address}; elif command -v setnode >/dev/null 2>&1; then setnode {self.vm_name} {ip_address}; else hostnamectl set-hostname {self.vm_name} && echo '{ip_address} {self.vm_name}.lps.ufrj.br {self.vm_name}' >> /etc/hosts; fi"
        params = {
            "command": command(),
            "ip_address": ip_address,
            "vm_name": self.vm_name,
            "ansible_host": self.base_ip,
        }
        return self.ansible.run_playbook("configure_network.yaml", self.vm_init_name, params, dry_run=self.dry_run)

    def create(self, snapname: str = "base") -> bool:
        """Orchestrate the complete creation of a virtual machine."""
        logger.info(f"Restoring base image into host {self.host_node} for {self.vm_name}...")
        ok = self.restore()
        sleep(40)
        if not ok:
            return False
        logger.info(f"Configuring network into {self.vm_name}...")
        ok = self.configure_network()
        if not ok:
            return False
        self.reboot()
        return True
