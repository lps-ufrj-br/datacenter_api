from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Optional

import yaml
from pydantic import BaseModel, Field

from datacenter import get_data_path


class ToolComponentSpec(BaseModel):
    hosts: str
    repo_url: str
    branch: str = "main"
    search_paths: List[str] = Field(default_factory=list)
    default_path: str
    make_target: str = "setup-tools"
    update_target: Optional[str] = None


class ToolsCatalog(BaseModel):
    components: Dict[str, ToolComponentSpec] = Field(default_factory=dict)


class HostToolStatus(BaseModel):
    host: str
    component: str
    repo_path: Optional[str] = None
    exists: bool = False
    branch: Optional[str] = None
    local_commit: Optional[str] = None
    remote_commit: Optional[str] = None
    dirty: bool = False
    status: str = "UNKNOWN"
    error: Optional[str] = None


class HostToolSyncResult(BaseModel):
    host: str
    component: str
    repo_path: Optional[str] = None
    commit_before: Optional[str] = None
    commit_after: Optional[str] = None
    dirty: bool = False
    cloned: bool = False
    setup_tools_ran: bool = False
    setup_tools_ok: bool = False
    status: str = "UNKNOWN"
    error: Optional[str] = None


def load_tools_catalog(path: Optional[str] = None) -> ToolsCatalog:
    catalog_path = Path(path) if path else Path(get_data_path()) / "tools_repos.yaml"
    if not catalog_path.is_file():
        raise FileNotFoundError(f"Tools catalog not found: {catalog_path}")
    raw = yaml.safe_load(catalog_path.read_text(encoding="utf-8")) or {}
    return ToolsCatalog(**raw)
