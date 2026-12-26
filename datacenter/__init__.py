__all__ = []

import os
import json
from typing import Dict, Any

# Automatically load environment variables from config.env or .env if present
try:
    from dotenv import load_dotenv
    _base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    _config_env = os.path.join(_base_dir, "config.env")
    _dot_env = os.path.join(_base_dir, ".env")
    if os.path.isfile(_config_env):
        load_dotenv(_config_env)
    elif os.path.isfile(_dot_env):
        load_dotenv(_dot_env)
except ImportError:
    pass

def _get_default_data_path() -> str:
    """Return default data directory path relative to project repository."""
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_dir, "data")

def get_data_path() -> str:
    """Return the resolved data directory path."""
    return os.environ.get("DATACENTER_DATA_PATH") or _get_default_data_path()


def get_templates_path() -> str:
    """Return the templates directory path under data/."""
    return os.path.join(get_data_path(), "templates")


def get_cluster_config() -> Dict[str, Any]:
    """
    Load and return the cluster configuration dictionary from JSON.

    Reads the base configuration path from the DATACENTER_DATA_PATH environment variable,
    falling back to local repository's data/ folder.

    Returns:
        Dict[str, Any]: Configuration dictionary for clusters, nodes, images, and storages.
    """
    data_path = os.environ.get("DATACENTER_DATA_PATH") or _get_default_data_path()
    with open(os.path.join(data_path, "cluster.json"), "r") as f:
        return json.load(f)

def get_host_path() -> str:
    """
    Return the path to the Ansible inventory hosts file.

    Returns:
        str: Absolute path to the hosts inventory file.
    """
    data_path = os.environ.get("DATACENTER_DATA_PATH") or _get_default_data_path()
    return os.path.join(data_path, "hosts")

def get_playbook_path() -> str:
    """
    Return the base directory where Ansible playbooks are located.

    Returns:
        str: Absolute path to the playbooks directory.
    """
    data_path = os.environ.get("DATACENTER_DATA_PATH") or _get_default_data_path()
    return os.path.join(data_path, "playbooks")

def get_master_key() -> str:
    """
    Retrieve the cluster administrative master key from the CLUSTER_MASTER_KEY environment variable.
    If not set and running interactively, prompt the user for the key.

    Returns:
        str: Master key string.
    """
    key = os.environ.get("CLUSTER_MASTER_KEY", "")
    if not key:
        import sys
        if sys.stdin.isatty():
            import getpass
            key = getpass.getpass("Enter CLUSTER_MASTER_KEY: ")
            os.environ["CLUSTER_MASTER_KEY"] = key
    return key

def get_worknode_base_ip() -> str:
    """
    Return the base/initial IP address used by restored worknode VM images
    before host-specific network configuration. Defaults to 10.1.1.210.
    """
    return os.environ.get("WORKNODE_BASE_IP", "10.1.1.210")

def get_worknode_base_host() -> str:
    """
    Return the base/initial hostname in the Ansible inventory representing the base VM.
    Defaults to 'slurm-node'.
    """
    return os.environ.get("WORKNODE_BASE_HOST", "slurm-node")

from datacenter.client.ansible_client import Command, AnsibleClient
__all__.extend(["Command", "AnsibleClient"])

from . import proxmox
__all__.extend(proxmox.__all__)
from .proxmox import *

from . import slurm
__all__.extend(slurm.__all__)
from .slurm import *
