# ==============================================================================
# Makefile for Datacenter Orchestration Suite
# Target: Caloba Cluster (Debian 13 / Proxmox VE / SLURM)
# ==============================================================================

SHELL := /bin/bash
.DEFAULT_GOAL := help

VENV ?= .venv
PYTHON ?= $(VENV)/bin/python
PIP ?= $(VENV)/bin/pip

.PHONY: help venv install test check lint status clean

help:
	@echo "======================================================================"
	@echo " Caloba Datacenter Orchestrator (CLI: play)"
	@echo "======================================================================"
	@echo "Available make targets:"
	@echo "  make venv     - Create modern Python virtual environment ($(VENV))"
	@echo "  make install  - Install datacenter package in editable mode"
	@echo "  make test     - Run pytest test suite"
	@echo "  make check    - Validate cluster topology and host definitions"
	@echo "  make status   - Execute 'play status' overview"
	@echo "  make clean    - Remove build artifacts, pycache, and temporary files"
	@echo "======================================================================"

venv:
	@if [ ! -d "$(VENV)" ]; then \
		echo "[+] Creating virtual environment in $(VENV)..."; \
		python3 -m venv $(VENV); \
		$(PIP) install --upgrade pip setuptools wheel; \
	fi

install: venv
	@echo "[+] Installing datacenter in editable mode..."
	@$(PIP) install -e .
	@echo "[✔] Installed! Activate with: source activate.sh"

test:
	@if [ -f "$(PYTHON)" ]; then \
		$(PYTHON) -m pytest tests/ -v; \
	else \
		pytest tests/ -v || python3 -m pytest tests/ -v; \
	fi

check:
	@play check 2>/dev/null || python3 -c "from datacenter import get_cluster_config; cfg=get_cluster_config(); print(f'Loaded {len(cfg.get(\"clusters\", {}))} clusters successfully.')"

status:
	@play status

clean:
	@rm -rf build/ dist/ *.egg-info .pytest_cache/ .coverage
	@find . -type d -name "__pycache__" -exec rm -rf {} +
