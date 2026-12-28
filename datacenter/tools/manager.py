from __future__ import annotations

import json
import shlex
from typing import List, Optional

from datacenter.client.ansible_client import AnsibleClient
from datacenter.tools.config import (
    HostToolStatus,
    HostToolSyncResult,
    ToolComponentSpec,
    ToolsCatalog,
    load_tools_catalog,
)


def _build_status_script(spec: ToolComponentSpec, explicit_path: Optional[str], branch: str) -> str:
    paths = [explicit_path] if explicit_path else list(spec.search_paths)
    if spec.default_path not in paths:
        paths.append(spec.default_path)
    paths_bash = " ".join(shlex.quote(p) for p in paths)
    q_branch = shlex.quote(branch)

    return f"""
set -u
FOUND=""
for p in {paths_bash}; do
    if [ -d "$p/.git" ]; then
        FOUND="$p"
        break
    fi
done

if [ -z "$FOUND" ]; then
    python3 -c 'import json; print(json.dumps({{"exists": False, "repo_path": None, "status": "MISSING"}}))'
    exit 0
fi

cd "$FOUND" || exit 1
CUR_BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "")
LOCAL_SHA=$(git rev-parse --short HEAD 2>/dev/null || echo "")
DIRTY_OUT=$(git status --porcelain 2>/dev/null || echo "")
DIRTY=0
[ -n "$DIRTY_OUT" ] && DIRTY=1
git fetch -q origin {q_branch} 2>/dev/null || true
REMOTE_SHA=$(git rev-parse --short "origin/{branch}" 2>/dev/null || echo "")

if [ "$DIRTY" -eq 1 ]; then
    STATUS="DIRTY"
elif [ -n "$REMOTE_SHA" ] && [ "$LOCAL_SHA" != "$REMOTE_SHA" ]; then
    STATUS="BEHIND"
else
    STATUS="UP2DATE"
fi

python3 - "$FOUND" "$CUR_BRANCH" "$LOCAL_SHA" "$REMOTE_SHA" "$DIRTY" "$STATUS" <<'PY'
import json, sys
print(json.dumps({{
    "exists": True,
    "repo_path": sys.argv[1],
    "branch": sys.argv[2],
    "local_commit": sys.argv[3],
    "remote_commit": sys.argv[4] or None,
    "dirty": sys.argv[5] == "1",
    "status": sys.argv[6],
}}))
PY
""".strip()


def _build_sync_script(
    spec: ToolComponentSpec,
    explicit_path: Optional[str],
    branch: str,
    clone_if_missing: bool,
    reset: bool,
    only_if_changed: bool,
    dry_run: bool,
    make_target: Optional[str] = None,
) -> str:
    paths = [explicit_path] if explicit_path else list(spec.search_paths)
    default_path = explicit_path or spec.default_path
    if default_path not in paths:
        paths.append(default_path)
    paths_bash = " ".join(shlex.quote(p) for p in paths)
    q_default = shlex.quote(default_path)
    q_url = shlex.quote(spec.repo_url)
    q_branch = shlex.quote(branch)
    q_target = shlex.quote(make_target or spec.make_target)

    return f"""
set -u
FOUND=""
CLONED=0
for p in {paths_bash}; do
    if [ -d "$p/.git" ]; then
        FOUND="$p"
        break
    fi
done

if [ -z "$FOUND" ]; then
    if [ "{1 if clone_if_missing else 0}" -eq 1 ]; then
        if [ "{1 if dry_run else 0}" -eq 1 ]; then
            python3 - {q_default} <<'PY'
import json, sys
print(json.dumps({{"repo_path": sys.argv[1], "cloned": True, "status": "WOULD_CLONE_AND_SYNC"}}))
PY
            exit 0
        fi
        mkdir -p "$(dirname {q_default})"
        if ! ERR=$(git clone -b {q_branch} {q_url} {q_default} 2>&1); then
            python3 - {q_default} "$ERR" <<'PY'
import json, sys
print(json.dumps({{"repo_path": sys.argv[1], "status": "FAILED", "error": sys.argv[2]}}))
PY
            exit 0
        fi
        FOUND={q_default}
        CLONED=1
    else
        python3 -c 'import json; print(json.dumps({{"repo_path": None, "status": "MISSING", "error": "Repo not found and --no-clone-if-missing set"}}))'
        exit 0
    fi
fi

cd "$FOUND" || exit 1
BEFORE=$(git rev-parse --short HEAD 2>/dev/null || echo "")
DIRTY_OUT=$(git status --porcelain 2>/dev/null || echo "")
DIRTY=0
[ -n "$DIRTY_OUT" ] && DIRTY=1

if [ "{1 if dry_run else 0}" -eq 1 ]; then
    git fetch -q origin {q_branch} 2>/dev/null || true
    TARGET_SHA=$(git rev-parse --short "origin/{branch}" 2>/dev/null || echo "$BEFORE")
    ST="WOULD_SYNC"
    if [ "$DIRTY" -eq 1 ] && [ "{1 if reset else 0}" -eq 0 ]; then
        ST="DIRTY_SKIPPED"
    fi
    python3 - "$FOUND" "$BEFORE" "$TARGET_SHA" "$DIRTY" "$ST" <<'PY'
import json, sys
print(json.dumps({{
    "repo_path": sys.argv[1],
    "commit_before": sys.argv[2],
    "commit_after": sys.argv[3],
    "dirty": sys.argv[4] == "1",
    "status": sys.argv[5],
}}))
PY
    exit 0
fi

if [ "$DIRTY" -eq 1 ] && [ "{1 if reset else 0}" -eq 0 ]; then
    python3 - "$FOUND" "$BEFORE" <<'PY'
import json, sys
print(json.dumps({{
    "repo_path": sys.argv[1],
    "commit_before": sys.argv[2],
    "commit_after": sys.argv[2],
    "dirty": True,
    "status": "DIRTY_SKIPPED",
    "error": "Working tree has local modifications (re-run with --reset to discard)",
}}))
PY
    exit 0
fi

if ! ERR=$(git fetch origin {q_branch} 2>&1); then
    python3 - "$FOUND" "$BEFORE" "$ERR" <<'PY'
import json, sys
print(json.dumps({{"repo_path": sys.argv[1], "commit_before": sys.argv[2], "status": "FAILED", "error": "git fetch failed: " + sys.argv[3]}}))
PY
    exit 0
fi

if [ "$DIRTY" -eq 1 ] && [ "{1 if reset else 0}" -eq 1 ]; then
    if ! ERR=$(git reset --hard "origin/{branch}" 2>&1); then
        python3 - "$FOUND" "$BEFORE" "$ERR" <<'PY'
import json, sys
print(json.dumps({{"repo_path": sys.argv[1], "commit_before": sys.argv[2], "dirty": True, "status": "FAILED", "error": "git reset failed: " + sys.argv[3]}}))
PY
        exit 0
    fi
else
    if ! ERR=$(git pull --ff-only origin {q_branch} 2>&1); then
        python3 - "$FOUND" "$BEFORE" "$ERR" <<'PY'
import json, sys
print(json.dumps({{"repo_path": sys.argv[1], "commit_before": sys.argv[2], "status": "FAILED", "error": "git pull failed: " + sys.argv[3]}}))
PY
        exit 0
    fi
fi

AFTER=$(git rev-parse --short HEAD 2>/dev/null || echo "")
CHANGED=0
if [ "$CLONED" -eq 1 ] || [ "$BEFORE" != "$AFTER" ]; then
    CHANGED=1
fi

RAN_MAKE=0
MAKE_OK=0
MAKE_ERR=""
if [ "{1 if only_if_changed else 0}" -eq 0 ] || [ "$CHANGED" -eq 1 ]; then
    RAN_MAKE=1
    if MAKE_OUT=$(SKIP_GIT_PULL=1 make {q_target} 2>&1); then
        MAKE_OK=1
    else
        MAKE_OK=0
        MAKE_ERR="$MAKE_OUT"
    fi
fi

if [ "$RAN_MAKE" -eq 1 ] && [ "$MAKE_OK" -eq 0 ]; then
    STATUS="MAKE_FAILED"
elif [ "$CLONED" -eq 1 ]; then
    STATUS="CLONED"
elif [ "$CHANGED" -eq 1 ]; then
    STATUS="UPDATED"
else
    STATUS="UP2DATE"
fi

python3 - "$FOUND" "$BEFORE" "$AFTER" "$DIRTY" "$CLONED" "$RAN_MAKE" "$MAKE_OK" "$STATUS" "$MAKE_ERR" <<'PY'
import json, sys
err = sys.argv[9].strip()
if len(err) > 400:
    err = err[-400:]
print(json.dumps({{
    "repo_path": sys.argv[1],
    "commit_before": sys.argv[2],
    "commit_after": sys.argv[3],
    "dirty": sys.argv[4] == "1",
    "cloned": sys.argv[5] == "1",
    "setup_tools_ran": sys.argv[6] == "1",
    "setup_tools_ok": sys.argv[7] == "1",
    "status": sys.argv[8],
    "error": err or None,
}}))
PY
""".strip()


def _parse_json_tail(stdout: str) -> dict:
    raw = stdout.strip()
    if not raw:
        raise ValueError("Empty remote output")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        idx = raw.rfind("{")
        if idx != -1:
            return json.loads(raw[idx:])
        raise


class ToolsSyncManager:
    """Orchestrates git repo inspection and `make setup-tools` sync across cluster hosts."""

    def __init__(
        self,
        ansible_client: Optional[AnsibleClient] = None,
        catalog_path: Optional[str] = None,
    ) -> None:
        self.ansible = ansible_client or AnsibleClient()
        self.catalog: ToolsCatalog = load_tools_catalog(catalog_path)

    def list_components(self) -> ToolsCatalog:
        return self.catalog

    def _resolve_components(self, component: Optional[str], sync_all: bool) -> List[str]:
        if sync_all or component == "all":
            return list(self.catalog.components.keys())
        if not component:
            raise ValueError("Specify a component name or pass --all.")
        if component not in self.catalog.components:
            valid = ", ".join(self.catalog.components.keys())
            raise ValueError(f"Unknown component '{component}'. Available: {valid}")
        return [component]

    def _resolve_update_components(self, component: Optional[str], update_all: bool) -> List[str]:
        updatable = [name for name, spec in self.catalog.components.items() if spec.update_target]
        if update_all or component == "all":
            if not updatable:
                raise ValueError("No components define an update_target in data/tools_repos.yaml.")
            return updatable
        if not component:
            valid = ", ".join(updatable)
            raise ValueError(f"Specify a component name ({valid}) or pass --all.")
        if component not in self.catalog.components:
            valid = ", ".join(updatable)
            raise ValueError(f"Unknown component '{component}'. Updatable components: {valid}")
        if not self.catalog.components[component].update_target:
            valid = ", ".join(updatable)
            raise ValueError(
                f"Component '{component}' is not enabled for `play tools update`. "
                f"Supported components: {valid} (use `play tools sync {component}` for setup-tools)."
            )
        return [component]

    def check_status(
        self,
        component: Optional[str] = None,
        hosts_override: Optional[str] = None,
        path_override: Optional[str] = None,
        branch_override: Optional[str] = None,
    ) -> List[HostToolStatus]:
        names = self._resolve_components(component, sync_all=(component is None))
        all_statuses: List[HostToolStatus] = []

        for name in names:
            spec = self.catalog.components[name]
            target_hosts = hosts_override or spec.hosts
            branch = branch_override or spec.branch
            cmd = _build_status_script(spec, path_override, branch)
            res_map = self.ansible.run_remote_command(hosts=target_hosts, command=cmd, become=True, quiet=True)
            if not res_map:
                all_statuses.append(
                    HostToolStatus(
                        host=target_hosts,
                        component=name,
                        status="NO_HOSTS",
                        error=f"No hosts matched '{target_hosts}' in inventory.",
                    )
                )
                continue

            for host, r in sorted(res_map.items()):
                if r.unreachable or not r.ok:
                    all_statuses.append(
                        HostToolStatus(
                            host=host,
                            component=name,
                            status="UNREACHABLE" if r.unreachable else "ERROR",
                            error=r.stderr.strip() or f"rc={r.rc}",
                        )
                    )
                    continue
                try:
                    data = _parse_json_tail(r.stdout)
                    all_statuses.append(HostToolStatus(host=host, component=name, **data))
                except Exception as exc:
                    all_statuses.append(
                        HostToolStatus(
                            host=host,
                            component=name,
                            status="PARSE_ERROR",
                            error=f"{exc}: {r.stdout[:200]}",
                        )
                    )

        return all_statuses

    def _run_target_across_components(
        self,
        names: List[str],
        *,
        use_update_target: bool = False,
        hosts_override: Optional[str] = None,
        path_override: Optional[str] = None,
        branch_override: Optional[str] = None,
        clone_if_missing: bool = True,
        reset: bool = False,
        only_if_changed: bool = False,
        dry_run: bool = False,
    ) -> List[HostToolSyncResult]:
        all_results: List[HostToolSyncResult] = []

        for name in names:
            spec = self.catalog.components[name]
            target_hosts = hosts_override or spec.hosts
            branch = branch_override or spec.branch
            make_target = spec.update_target if use_update_target else spec.make_target
            cmd = _build_sync_script(
                spec=spec,
                explicit_path=path_override,
                branch=branch,
                clone_if_missing=clone_if_missing,
                reset=reset,
                only_if_changed=only_if_changed,
                dry_run=dry_run,
                make_target=make_target,
            )
            res_map = self.ansible.run_remote_command(hosts=target_hosts, command=cmd, become=True, quiet=True)
            if not res_map:
                all_results.append(
                    HostToolSyncResult(
                        host=target_hosts,
                        component=name,
                        status="NO_HOSTS",
                        error=f"No hosts matched '{target_hosts}' in inventory.",
                    )
                )
                continue

            for host, r in sorted(res_map.items()):
                if r.unreachable or not r.ok:
                    all_results.append(
                        HostToolSyncResult(
                            host=host,
                            component=name,
                            status="UNREACHABLE" if r.unreachable else "ERROR",
                            error=r.stderr.strip() or f"rc={r.rc}",
                        )
                    )
                    continue
                try:
                    data = _parse_json_tail(r.stdout)
                    all_results.append(HostToolSyncResult(host=host, component=name, **data))
                except Exception as exc:
                    all_results.append(
                        HostToolSyncResult(
                            host=host,
                            component=name,
                            status="PARSE_ERROR",
                            error=f"{exc}: {r.stdout[:200]}",
                        )
                    )

        return all_results

    def sync(
        self,
        component: Optional[str] = None,
        sync_all: bool = False,
        hosts_override: Optional[str] = None,
        path_override: Optional[str] = None,
        branch_override: Optional[str] = None,
        clone_if_missing: bool = True,
        reset: bool = False,
        only_if_changed: bool = False,
        dry_run: bool = False,
    ) -> List[HostToolSyncResult]:
        names = self._resolve_components(component, sync_all=sync_all)
        return self._run_target_across_components(
            names,
            use_update_target=False,
            hosts_override=hosts_override,
            path_override=path_override,
            branch_override=branch_override,
            clone_if_missing=clone_if_missing,
            reset=reset,
            only_if_changed=only_if_changed,
            dry_run=dry_run,
        )

    def update(
        self,
        component: Optional[str] = None,
        update_all: bool = False,
        hosts_override: Optional[str] = None,
        path_override: Optional[str] = None,
        branch_override: Optional[str] = None,
        clone_if_missing: bool = True,
        reset: bool = False,
        only_if_changed: bool = False,
        dry_run: bool = False,
    ) -> List[HostToolSyncResult]:
        """Git pull and run `make update` on supported compute/infra components (slurmcontrol, worknode, hostnode)."""
        names = self._resolve_update_components(component, update_all=update_all)
        return self._run_target_across_components(
            names,
            use_update_target=True,
            hosts_override=hosts_override,
            path_override=path_override,
            branch_override=branch_override,
            clone_if_missing=clone_if_missing,
            reset=reset,
            only_if_changed=only_if_changed,
            dry_run=dry_run,
        )
