from typing import List, Optional, Callable, Any
import typer
from rich.console import Console

from datacenter.parsers.cli_utils import parse_host_pattern
from datacenter.parsers.vm_config import parse_vm_config, VMConfig

console = Console()

CONTEXT_SETTINGS = {"help_option_names": ["-h", "--help"]}

vm_app = typer.Typer(
    help="Proxmox VE Virtual Machine operations (lifecycle, snapshots, resources, and shell execution).",
    no_args_is_help=True,
    context_settings=CONTEXT_SETTINGS,
)


def execute_on_vms(
    name_pattern: str,
    dry_run: bool,
    verbose: bool,
    action: Callable[[Any], None],
    base_ip: Optional[str] = None,
    base_host: Optional[str] = None,
) -> None:
    """Apply an operation across multiple VMs matching a pattern."""
    from datacenter.proxmox.vm import VM
    names: List[str] = parse_host_pattern(name_pattern)
    for name in names:
        vm = VM(name, dry_run=dry_run, verbose=verbose, base_ip=base_ip, base_host=base_host)
        action(vm)


@vm_app.command("create", help="Create/restore one or more virtual machines from baseline images.")
def vm_create(
    name: str = typer.Option(..., "-n", "--name", help="Name or pattern of the VM(s) (e.g., 'caloba51', 'caloba[51-54]')."),
    base_ip: Optional[str] = typer.Option(
        None,
        "--base-ip",
        help="Target IP address of the base restored image (defaults to WORKNODE_BASE_IP in config.env).",
    ),
    base_host: Optional[str] = typer.Option(
        None,
        "--base-host",
        help="Target hostname in inventory of the base image (defaults to WORKNODE_BASE_HOST in config.env).",
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    execute_on_vms(name, dry_run, verbose, lambda vm: vm.create(), base_ip=base_ip, base_host=base_host)


@vm_app.command("destroy", help="Destroy one or more virtual machines and purge their disks.")
def vm_destroy(
    name: str = typer.Option(..., "-n", "--name", help="Name or pattern of the VM(s) (e.g., 'caloba51', 'caloba[51-54]')."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    execute_on_vms(name, dry_run, verbose, lambda vm: vm.destroy())


@vm_app.command("restore", help="Restore one or more virtual machines from their base image backup.")
def vm_restore(
    name: str = typer.Option(..., "-n", "--name", help="Name or pattern of the VM(s) (e.g., 'caloba51', 'caloba[51-54]')."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    execute_on_vms(name, dry_run, verbose, lambda vm: vm.restore())


@vm_app.command("start", help="Start one or more virtual machines.")
def vm_start(
    name: str = typer.Option(..., "-n", "--name", help="Name or pattern of the VM(s) (e.g., 'caloba51', 'caloba[51-54]')."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    execute_on_vms(name, dry_run, verbose, lambda vm: vm.start())


@vm_app.command("stop", help="Stop one or more virtual machines.")
def vm_stop(
    name: str = typer.Option(..., "-n", "--name", help="Name or pattern of the VM(s) (e.g., 'caloba51', 'caloba[51-54]')."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    execute_on_vms(name, dry_run, verbose, lambda vm: vm.stop())


@vm_app.command("reboot", help="Reboot one or more virtual machines.")
def vm_reboot(
    name: str = typer.Option(..., "-n", "--name", help="Name or pattern of the VM(s) (e.g., 'caloba51', 'caloba[51-54]')."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    execute_on_vms(name, dry_run, verbose, lambda vm: vm.reboot())


@vm_app.command("ping", help="Ping one or more virtual machines via Ansible.")
def vm_ping(
    name: str = typer.Option(..., "-n", "--name", help="Name or pattern of the VM(s) (e.g., 'caloba51', 'caloba[51-54]')."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    execute_on_vms(name, dry_run, verbose, lambda vm: vm.ping())


@vm_app.command("snapshot", help="Create or delete snapshots for one or more VMs.")
def vm_snapshot(
    name: str = typer.Option(..., "-n", "--name", help="Name or pattern of the VM(s) (e.g., 'caloba51', 'caloba[51-54]')."),
    snapname: str = typer.Option(..., "-s", "--snapname", help="Identifier name for the snapshot."),
    delete: bool = typer.Option(False, "-d", "--delete", help="If specified, deletes the named snapshot instead of creating it."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    def _run_action(vm: VM) -> None:
        if delete:
            vm.delete_snapshot(snapname)
        else:
            vm.snapshot(snapname)

    execute_on_vms(name, dry_run, verbose, _run_action)


@vm_app.command("options", help="Update hardware resources and boot options for one or more VMs.")
def vm_options(
    name: str = typer.Option(..., "-n", "--name", help="Name or pattern of the VM(s) (e.g., 'caloba51', 'caloba[51-54]')."),
    boot: Optional[bool] = typer.Option(None, "--boot", help="Configure whether the VM starts automatically on host boot (onboot=1)."),
    sockets: Optional[int] = typer.Option(None, "--sockets", help="Number of virtual CPU sockets."),
    cores: Optional[int] = typer.Option(None, "--cores", help="Number of CPU cores per socket."),
    memory: Optional[int] = typer.Option(None, "--memory", help="Amount of RAM allocated to the VM in Megabytes (MB)."),
    cpu: Optional[str] = typer.Option(None, "--cpu", help="Proxmox CPU emulation model (e.g., 'host', 'kvm64')."),
    balloon: Optional[int] = typer.Option(None, "--balloon", help="Minimum memory allocated for dynamic ballooning in MB (0 to disable)."),
    set_device_from_config: bool = typer.Option(False, "--set-device-from-config", help="Apply PCI/GPU passthrough configuration as defined in cluster.json."),
    remove_unused_disks: bool = typer.Option(False, "--remove-unused-disks", help="Remove residual unused disk references (unused0)."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Execute in simulation mode without applying real changes."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable verbose output (-vv) for debugging."),
) -> None:
    execute_on_vms(
        name,
        dry_run,
        verbose,
        lambda vm: vm.set_options(
            on_boot=boot,
            sockets=sockets,
            cores=cores,
            memory_mb=memory,
            cpu=cpu,
            balloon=balloon,
            set_device_from_config=set_device_from_config,
            remove_unused_disks=remove_unused_disks,
        ),
    )

__all__ = ["vm_app", "VMConfig", "parse_vm_config"]
