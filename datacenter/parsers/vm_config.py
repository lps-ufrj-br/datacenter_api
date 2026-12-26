from dataclasses import dataclass
from typing import Optional, Dict, Any


@dataclass
class VMConfig:
    """Strongly typed representation of a virtual machine configuration from cluster.json."""
    name: str
    vmid: int
    ip_address: str
    host: str
    cores: int
    sockets: int = 1
    memory_mb: int = 28672
    storage: str = "storage01"
    image: str = "base"
    pci: Optional[str] = None
    cpu: str = "host"
    balloon: int = 0


def parse_vm_config(vm_name: str, raw_dict: Dict[str, Any]) -> VMConfig:
    """
    Parse and validate raw VM dictionary entry from cluster.json into VMConfig.
    """
    if vm_name not in raw_dict.get("vm", {}):
        raise KeyError(f"VM '{vm_name}' not defined in cluster configuration.")

    data = raw_dict["vm"][vm_name]
    return VMConfig(
        name=vm_name,
        vmid=int(data.get("vmid")),
        ip_address=data.get("ip_address"),
        host=data.get("host"),
        cores=int(data.get("cores", 1)),
        sockets=int(data.get("sockets", 1)),
        memory_mb=int(data.get("memory", data.get("memory_mb", 28672))),
        storage=data.get("storage", "storage01"),
        image=data.get("image", "base"),
        pci=data.get("pci", None),
        cpu=data.get("cpu", "host"),
        balloon=int(data.get("balloon", 0)),
    )
