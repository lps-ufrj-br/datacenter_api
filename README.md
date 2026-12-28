# LPS Datacenter Orchestration API & `play` CLI (`datacenter_api`)

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](#)
[![CLI](https://img.shields.io/badge/CLI-Typer%20%2B%20Rich-009688)](#)
[![Proxmox](https://img.shields.io/badge/Proxmox%20VE-REST%20API-E57000)](#)
[![Ansible](https://img.shields.io/badge/Automation-Ansible-EE0000?logo=ansible&logoColor=white)](#)

Cluster orchestration Python package and **`play`** command-line tool for managing **Proxmox VE** clusters, virtual machines, **SLURM** services, remote repository syncs, unified identity/VPN onboarding, and stress-test diagnostics on the **LPS / Caloba Cluster**.

> **Cluster Documentation & How-To Guides:** General cluster architecture, server inventory, SLURM/Singularity user guides, and bare-metal admin guides have been centralized in the umbrella repository: **[`lps-ufrj-br/datacenter`](https://github.com/lps-ufrj-br/datacenter)** (`docs/ARCHITECTURE.md`, `docs/INVENTORY.md`, `docs/RUNBOOK.md`, and `docs/guides/`).

---

## Repository Contents

- **`datacenter/`** — Python package implementing the `play` CLI, Proxmox VE REST client, Ansible runners, and identity/VPN/SMTP helpers.
- **`data/`** — Cluster inventory (`hosts`, `cluster.json`, `tools_repos.yaml`, `slurm.yaml`).
- **`scripts/`** — Diagnostic & SLURM CPU/GPU stress test suite ([`scripts/README.md`](scripts/README.md)).
- **`PROPOSTA_PLAY.md`** — Architecture & design notes for the `play` CLI ([`PROPOSTA_PLAY.md`](PROPOSTA_PLAY.md)).

---

## Installation & Environment Activation

```bash
# Activate the local virtual environment
source activate.sh

# Or install in editable mode
pip install -e .

# Verify CLI
play --help
```

---

## Proxmox VE API Token Setup

The `play` CLI communicates directly with the Proxmox VE REST API (`:8006`). Use a **Proxmox API Token** (recommended) or master password fallback.

### Option A — Proxmox Web GUI
1. Open the Proxmox VE Web UI (e.g., `https://10.1.1.101:8006`).
2. Go to **Datacenter → Permissions → API Tokens → Add**:
   - **User:** `root@pam` (or a dedicated automation user)
   - **Token ID:** `play`
   - **Privilege Separation:** unchecked
3. Copy the generated **Token Secret** immediately.

### Option B — Proxmox Host Terminal
```bash
pveum user token add root@pam play --privsep 0
```

### Environment Configuration (`config.env` / `activate.sh`)
```bash
# Proxmox API Token authentication (Recommended)
export PROXMOX_USER="root@pam"
export PROXMOX_TOKEN_NAME="play"
export PROXMOX_TOKEN_VALUE="e7c6d5b4-a3f2-4e1d-8b0a-9876543210ab"
export PROXMOX_VERIFY_SSL="false"

# Fallback: Password authentication (used if token is not set)
export PROXMOX_PASSWORD="your-master-key-here"
```

---

## `play` CLI Usage Reference

### Node Pattern Syntax (`-n` / `--name`)

| Pattern | Expansion Example |
| :--- | :--- |
| Single node (`caloba51`) | `caloba51` |
| Bracket range (`caloba[51-54]`) | `caloba51`, `caloba52`, `caloba53`, `caloba54` |
| Hyphen range (`caloba10-14`) | `caloba10` through `caloba14` |
| Combined (`caloba10-21,60-71,50`) | CPU (`10–21`), GPU (`60–71`), and CPU-large (`50`) |

### 1. Proxmox Cluster Management (`play cluster`)
```bash
play cluster ping -n gpu
play cluster create -n cpu-large
play cluster reboot -n cpu-large
play cluster destroy -n cpu-large
```
*(All commands support `--dry-run` and `-v` / `--verbose`.)*

### 2. Virtual Machine Lifecycle & Snapshots (`play vm`)
```bash
# Provision / destroy / ping / power control
play vm create -n caloba[51-54]
play vm destroy -n caloba51
play vm ping -n caloba10-21
play vm start -n caloba[60-71]
play vm stop -n caloba51
play vm reboot -n caloba[10-21]

# Disk snapshots (--vmstate 0)
play vm snapshot -n caloba[51-54] -s pre_update
play vm delsnapshot -n caloba[51-54] -s pre_update

# Parallel remote command execution (Ansible)
play vm run -n caloba[51-54] -c "sudo apt update && sudo apt install -y htop nvtop"

# Hardware options (qm set)
play vm options -n caloba[10-21] --sockets 2 --cores 8 --memory 32768
play vm options -n caloba[60-71] --set-device-from-config
play vm options -n caloba50 --boot --cpu host --balloon 0
```

### 3. SLURM Orchestration (`play slurm`)
```bash
play slurm restart
play slurm restart --dry-run -v
```

### 4. Unified Identity & VPN Onboarding (`play user`, `play auth`, `play vpn`)
```bash
play user list
play user audit

# Full onboarding: LDAP + Kerberos + OpenVPN + welcome email
play user create maria.silva \
  --first-name "Maria" \
  --last-name "Silva" \
  --mail maria.silva@lps.ufrj.br \
  --with-vpn \
  --send-email \
  --split-email \
  -d ./onboarding-maria

# Safe offboarding (revokes VPN + locks Kerberos; add --delete for permanent removal)
play user revoke maria.silva
play user revoke maria.silva --delete --clear-2fa

# Direct service helpers
play auth list
play auth groups
play auth backup
play vpn list --status VALID
play vpn sync-ldap --dry-run
play vpn backup
```

### 5. Remote Repo Sync & Production Update (`play tools`)
Configured via [`data/tools_repos.yaml`](data/tools_repos.yaml):
```bash
play tools list
play tools status

# Sync CLI tools (`make setup-tools`) across any component
play tools sync authenticator
play tools sync openvpn
play tools sync worknode --hosts caloba10,caloba11
play tools sync --all

# Safe production rollout (`make update`) — restricted to slurmcontrol, worknode, hostnode
play tools update slurmcontrol
play tools update worknode --hosts caloba10      # canary single node first
play tools update worknode                       # all compute worknodes in parallel
play tools update hostnode                       # all Proxmox VE physical hostnodes
play tools update --all                          # updates slurmcontrol, worknode & hostnode
```

### 6. SMTP Email Notifications (`play notify`)
Configured via [`config.env.example`](config.env.example) (`cluster@lps.ufrj.br`):
```bash
play notify config
play notify test --to admin@lps.ufrj.br
```

---

## Testing

```bash
pytest -v tests/
```
