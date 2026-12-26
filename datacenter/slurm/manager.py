__all__ = ["SlurmManager"]

from typing import Dict, Any, List, Optional
from loguru import logger

from datacenter.client.ansible_client import AnsibleClient, Command
from datacenter.parsers.slurm_config import SlurmNodeStatus, parse_sinfo_output, parse_slurm_partitions
from datacenter import get_cluster_config


class SlurmManager:
    """
    Service manager and automation orchestrator for the High-Performance Computing (HPC) SLURM cluster.
    Controls daemons (slurmctld, slurmdbd, slurmd), Munge keys, and queue state.
    """

    def __init__(
        self,
        dry_run: bool = False,
        verbose: bool = False,
    ) -> None:
        self.dry_run: bool = dry_run
        self.verbose: bool = verbose
        self.cluster_config: Dict[str, Any] = get_cluster_config()
        self.ansible: AnsibleClient = AnsibleClient(verbose=verbose)
        self.partitions = parse_slurm_partitions(self.cluster_config)

    def ping(self) -> bool:
        """Test Ansible ping connectivity to all SLURM compute nodes and master."""
        logger.info("Pinging SLURM master and compute nodes...")
        ok_master = self.ansible.run_playbook("ping.yaml", "slurmctld", dry_run=self.dry_run)
        ok_vms = self.ansible.run_playbook("ping.yaml", "vm", dry_run=self.dry_run)
        return ok_master and ok_vms

    def restart(self) -> bool:
        """
        Restart and synchronize SLURM and Munge services across the cluster:
        1. Propagate munge keys from master
        2. Restart munge, slurmdbd, and slurmctld daemons on the master host
        3. Reload configurations via scontrol reconfigure
        4. Restart munge and slurmd across all compute nodes
        5. Restart munge on the login node
        """
        logger.info("Restarting SLURM controller on master...")
        cmd_master = Command("Restart slurm control...")
        cmd_master += "cp /etc/munge/munge.key /mnt/market_place/slurm_build"
        cmd_master += "sudo systemctl daemon-reload"
        cmd_master += "sudo systemctl start munge"
        cmd_master += "sudo systemctl enable slurmdbd"
        cmd_master += "sudo systemctl start slurmdbd"
        cmd_master += "sudo systemctl enable slurmctld"
        cmd_master += "sudo systemctl start slurmctld"
        cmd_master += "sudo scontrol reconfigure"
        ok1 = self.ansible.run_shell("slurmctld", cmd_master, dry_run=self.dry_run)

        logger.info("Synchronizing Munge key and restarting slurmd across compute nodes...")
        cmd_nodes = Command("Update munge key on nodes...")
        cmd_nodes += "cp /mnt/market_place/slurm_build/munge.key /etc/munge/"
        cmd_nodes += "chown munge:munge /etc/munge/munge.key"
        cmd_nodes += "chmod 400 /etc/munge/munge.key"
        cmd_nodes += "systemctl enable munge"
        cmd_nodes += "systemctl restart munge"
        cmd_nodes += "systemctl enable slurmd"
        cmd_nodes += "systemctl restart slurmd"
        ok2 = self.ansible.run_shell("vm", cmd_nodes, dry_run=self.dry_run)

        logger.info("Synchronizing Munge key on login node...")
        cmd_login = Command("Update munge key on login...")
        cmd_login += "cp /mnt/market_place/slurm_build/munge.key /etc/munge/"
        cmd_login += "chown munge:munge /etc/munge/munge.key"
        cmd_login += "chmod 400 /etc/munge/munge.key"
        cmd_login += "systemctl enable munge"
        cmd_login += "systemctl restart munge"
        ok3 = self.ansible.run_shell("login", cmd_login, dry_run=self.dry_run)

        return ok1 and ok2 and ok3

    def reconfigure(self) -> bool:
        """Trigger 'scontrol reconfigure' on master node to apply updated configs."""
        logger.info("Reloading Slurm configuration on master via scontrol reconfigure...")
        cmd = Command("scontrol reconfigure")
        cmd += "scontrol reconfigure"
        return self.ansible.run_shell("slurmctld", cmd, dry_run=self.dry_run)

    def apply_config(self, spec_file: Optional[str] = None) -> bool:
        """
        Compile and apply a SLURM YAML/JSON specification to the slurm-server master,
        publish to /mnt/market_place/slurm_build/slurm.conf, restart slurmctld,
        and restart slurmd across all declared compute workers.
        """
        import os
        from datacenter.parsers.slurm_config import (
            expand_slurm_nodes,
            load_slurm_spec,
            render_slurm_conf,
        )

        if spec_file is None:
            base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            spec_file = os.path.join(base_dir, "data", "slurm.yaml")

        logger.info(f"Loading SLURM specification from '{spec_file}'...")
        spec = load_slurm_spec(spec_file)
        rendered_conf = render_slurm_conf(spec)
        worker_nodes = expand_slurm_nodes(spec)
        worker_hosts = ",".join(worker_nodes) if worker_nodes else "vm"

        logger.info(
            f"Deploying compiled slurm.conf to slurm-server, marketplace, login-server, and workers ({worker_hosts})..."
        )
        return self.ansible.run_playbook(
            script="slurm_apply_config.yaml",
            hosts="slurmctld",
            extravars={
                "slurm_conf_content": rendered_conf,
                "worker_hosts": worker_hosts,
            },
            dry_run=self.dry_run,
        )

    def drain_node(self, node_name: str, reason: str = "Maintenance") -> bool:
        """Put a compute node into DRAIN state for maintenance."""
        logger.info(f"Draining node {node_name} (Reason: {reason})...")
        cmd = Command(f"scontrol drain {node_name}")
        cmd += f"scontrol update nodename={node_name} state=DRAIN reason='{reason}'"
        return self.ansible.run_shell("slurmctld", cmd, dry_run=self.dry_run)

    def resume_node(self, node_name: str) -> bool:
        """Resume a drained compute node back into active queue."""
        logger.info(f"Resuming node {node_name} to active state...")
        cmd = Command(f"scontrol resume {node_name}")
        cmd += f"scontrol update nodename={node_name} state=RESUME"
        return self.ansible.run_shell("slurmctld", cmd, dry_run=self.dry_run)
