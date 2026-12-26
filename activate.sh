#!/usr/bin/env bash
# ==============================================================================
# Caloba Datacenter Orchestrator - Environment Activation Script
# ==============================================================================

if [ -n "${ZSH_VERSION:-}" ]; then
    # shellcheck disable=SC2296
    SCRIPT_DIR="$(cd "$(dirname "${(%):-%x}")" && pwd)"
else
    SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi

export DATACENTER_DATA_PATH="${SCRIPT_DIR}/data"
export LOGURU_LEVEL="INFO"
export ANSIBLE_HOST_KEY_CHECKING="False"

# Check for config.env, .env or export default cluster key if provided
if [ -f "${SCRIPT_DIR}/config.env" ]; then
    # shellcheck disable=SC1091
    source "${SCRIPT_DIR}/config.env"
elif [ -f "${SCRIPT_DIR}/.env" ]; then
    # shellcheck disable=SC1091
    source "${SCRIPT_DIR}/.env"
fi

export CLUSTER_MASTER_KEY="${CLUSTER_ADMIN_MASTER_KEY:-${CLUSTER_MASTER_KEY:-}}"
export ANSIBLE_PASSWORD="${CLUSTER_MASTER_KEY}"

VENV_PATH="${SCRIPT_DIR}/.venv"

# Find a suitable python interpreter (Python >= 3.10 required)
find_python() {
    for cmd in python3.14 python3.12 python3.11 python3.10 python3; do
        if command -v "$cmd" >/dev/null 2>&1; then
            version=$("$cmd" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || echo "0.0")
            major=$(echo "$version" | cut -d. -f1)
            minor=$(echo "$version" | cut -d. -f2)
            if [ "$major" -ge 3 ] && [ "$minor" -ge 10 ]; then
                command -v "$cmd"
                return 0
            fi
        fi
    done
    return 1
}

# If existing venv uses an older python (< 3.10), remove it
if [ -d "$VENV_PATH" ]; then
    venv_py_version=$("${VENV_PATH}/bin/python" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || echo "0.0")
    v_major=$(echo "$venv_py_version" | cut -d. -f1)
    v_minor=$(echo "$venv_py_version" | cut -d. -f2)
    if [ "$v_major" -lt 3 ] || [ "$v_minor" -lt 10 ]; then
        echo "[!] Existing virtual environment uses Python ${venv_py_version} (required >= 3.10). Recreating..."
        rm -rf "$VENV_PATH"
    fi
fi

if [ -d "$VENV_PATH" ]; then
    echo "[+] Activating virtual environment at ${VENV_PATH}..."
    # shellcheck disable=SC1091
    source "${VENV_PATH}/bin/activate"
else
    PYTHON_BIN=$(find_python) || {
        echo "[ERROR] Python >= 3.10 is required, but none was found in PATH." >&2
        return 1 2>/dev/null || exit 1
    }
    echo "[*] Creating modern virtual environment at ${VENV_PATH} using ${PYTHON_BIN}..."
    "$PYTHON_BIN" -m venv "${VENV_PATH}"
    # shellcheck disable=SC1091
    source "${VENV_PATH}/bin/activate"
    pip install --upgrade pip
    pip install -e "${SCRIPT_DIR}"
fi

export PYTHONPATH="${SCRIPT_DIR}:${PYTHONPATH:-}"

# Prevent Zsh from expanding brackets in host patterns (e.g. play vm stop -n caloba[11-22])
if [ -n "${ZSH_VERSION:-}" ]; then
    alias play='noglob play'
fi

echo "[✔] Datacenter environment active!"
echo "    - CLI available: 'play --help'"
echo "    - Topology Path: ${DATACENTER_DATA_PATH}"
