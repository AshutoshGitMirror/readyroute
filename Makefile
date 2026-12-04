.PHONY: demo seed test verify-frozen audit sim-check routing-check scenarios

VENV := .venv
PYTHON := $(VENV)/bin/python
PYTEST := $(VENV)/bin/pytest
UVICORN := $(VENV)/bin/uvicorn

demo:
	@if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then \
		docker compose up --build; \
	else \
		echo "Docker unavailable: running local SQLite+Shapely fallback (recorded in STUBS.md)"; \
		$(PYTHON) scripts/run_local_demo.py; \
	fi

seed:
	$(PYTHON) scripts/seed_mumbai.py

test:
	$(PYTEST) -v

verify-frozen:
	$(PYTHON) scripts/verify_frozen.py

audit:
	$(PYTHON) scripts/audit.py

sim-check:
	$(PYTHON) scripts/sim_check.py

routing-check:
	$(PYTHON) scripts/routing_check.py

scenarios:
	$(PYTHON) eval/run_scenarios.py
