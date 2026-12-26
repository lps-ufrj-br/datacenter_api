from dataclasses import dataclass, field
import json
import os
from typing import Dict, List, Any, Optional
import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from datacenter.parsers.cli_utils import convert_name_in_list


@dataclass
class SlurmPartition:
    """Slurm partition configuration mapped to VM compute nodes."""
    name: str
    nodes: List[str] = field(default_factory=list)
    default: bool = False


@dataclass
class SlurmNodeStatus:
    """Live state of a Slurm compute node parsed from sinfo / scontrol."""
    node_name: str
    partition: str
    state: str
    cpus: int = 0
    memory_mb: int = 0
    reason: str = ""


@dataclass
class SlurmNodeDefinition:
    """Compute node declaration in slurm.yaml."""
    name: str
    cpus: int
    real_memory: int
    sockets: int = 1
    cores_per_socket: int = 1
    threads_per_core: int = 1
    gres: Optional[str] = None
    state: str = "UNKNOWN"


@dataclass
class SlurmPartitionDefinition:
    """Partition declaration in slurm.yaml."""
    name: str
    nodes: str
    default: bool = False
    max_time: str = "7-24:00:00"
    state: str = "UP"


@dataclass
class SlurmClusterSpec:
    """Complete specification of SLURM configuration."""
    cluster_name: str
    control_machine: str
    config: Dict[str, Any]
    nodes: List[SlurmNodeDefinition]
    partitions: List[SlurmPartitionDefinition]


def load_slurm_spec(file_path: str) -> SlurmClusterSpec:
    """
    Load and parse a SLURM configuration specification from YAML or JSON file.
    """
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"SLURM configuration file not found at: {file_path}")

    with open(file_path, "r") as f:
        if file_path.endswith(".json"):
            raw = json.load(f)
        else:
            raw = yaml.safe_load(f)

    if not isinstance(raw, dict):
        raise ValueError(
            f"Invalid SLURM spec file '{file_path}': expected a YAML/JSON mapping (did you mean 'data/slurm.yaml'?)."
        )

    missing = [k for k in ("config", "nodes", "partitions") if not raw.get(k)]
    if missing:
        raise ValueError(
            f"Invalid SLURM spec file '{file_path}': missing or empty required section(s): {', '.join(missing)}. "
            "Did you pass 'data/cluster.json' instead of 'data/slurm.yaml'?"
        )

    if not isinstance(raw["config"], dict):
        raise ValueError(f"Invalid SLURM spec file '{file_path}': 'config' must be a mapping.")
    if not isinstance(raw["nodes"], list):
        raise ValueError(f"Invalid SLURM spec file '{file_path}': 'nodes' must be a list.")
    if not isinstance(raw["partitions"], list):
        raise ValueError(f"Invalid SLURM spec file '{file_path}': 'partitions' must be a list.")

    nodes = [
        SlurmNodeDefinition(
            name=n["name"],
            cpus=int(n.get("cpus", 1)),
            real_memory=int(n.get("real_memory", 1024)),
            sockets=int(n.get("sockets", 1)),
            cores_per_socket=int(n.get("cores_per_socket", 1)),
            threads_per_core=int(n.get("threads_per_core", 1)),
            gres=n.get("gres"),
            state=n.get("state", "UNKNOWN"),
        )
        for n in raw["nodes"]
    ]

    partitions = [
        SlurmPartitionDefinition(
            name=p["name"],
            nodes=p["nodes"],
            default=bool(p.get("default", False)),
            max_time=str(p.get("max_time", "7-24:00:00")),
            state=str(p.get("state", "UP")),
        )
        for p in raw["partitions"]
    ]

    return SlurmClusterSpec(
        cluster_name=raw.get("cluster_name", "caloba"),
        control_machine=raw.get("control_machine", "slurm-server"),
        config=raw["config"],
        nodes=nodes,
        partitions=partitions,
    )


def expand_slurm_nodes(spec: SlurmClusterSpec) -> List[str]:
    """
    Expand all SLURM node definitions in spec.nodes (e.g. 'caloba[10-12]', 'caloba50')
    into a deduplicated, order-preserving list of individual hostnames.
    """
    expanded: List[str] = []
    seen = set()
    for node_def in spec.nodes:
        try:
            names = convert_name_in_list(node_def.name)
        except ValueError:
            names = [node_def.name]
        for host in names:
            if host not in seen:
                seen.add(host)
                expanded.append(host)
    return expanded


def render_slurm_conf(spec: SlurmClusterSpec, template_dir: Optional[str] = None) -> str:
    """
    Render a SlurmClusterSpec into slurm.conf content using Jinja2 template.
    """
    if template_dir is None:
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        template_dir = os.path.join(base_dir, "data", "templates")

    env = Environment(
        loader=FileSystemLoader(template_dir),
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=StrictUndefined,
    )
    template = env.get_template("slurm.conf.j2")

    return template.render(
        cluster_name=spec.cluster_name,
        control_machine=spec.control_machine,
        config=spec.config,
        nodes=spec.nodes,
        partitions=spec.partitions,
    )


def parse_slurm_partitions(raw_dict: Dict[str, Any]) -> Dict[str, SlurmPartition]:
    partitions: Dict[str, SlurmPartition] = {
        "gpu": SlurmPartition(name="gpu", default=True),
        "cpu": SlurmPartition(name="cpu"),
        "cpu-large": SlurmPartition(name="cpu-large"),
    }

    for vname in raw_dict.get("vm", {}).keys():
        if vname.startswith("caloba"):
            try:
                num = int(vname.replace("caloba", ""))
                if 60 <= num <= 99:
                    partitions["gpu"].nodes.append(vname)
                elif 10 <= num <= 21:
                    partitions["cpu"].nodes.append(vname)
                elif num == 50:
                    partitions["cpu-large"].nodes.append(vname)
            except ValueError:
                pass

    return partitions


def parse_sinfo_output(sinfo_stdout: str) -> List[SlurmNodeStatus]:
    nodes = []
    for line in sinfo_stdout.splitlines():
        parts = line.strip().split("|")
        if len(parts) >= 3:
            node_name = parts[0].strip()
            partition = parts[1].strip().replace("*", "")
            state = parts[2].strip().upper()
            cpus = int(parts[3].strip()) if len(parts) > 3 and parts[3].strip().isdigit() else 0
            mem = int(parts[4].strip()) if len(parts) > 4 and parts[4].strip().isdigit() else 0
            reason = parts[5].strip() if len(parts) > 5 else ""

            nodes.append(
                SlurmNodeStatus(
                    node_name=node_name,
                    partition=partition,
                    state=state,
                    cpus=cpus,
                    memory_mb=mem,
                    reason=reason,
                )
            )
    return nodes
