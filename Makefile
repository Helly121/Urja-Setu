PYTHON ?= python

.PHONY: test test-python test-prototype test-control-plane test-e2e test-fl test-sensors test-edge test-verticals test-transport test-security test-frontend lint build sim-only run-local export-onnx bench-all fl-run gen-certs attack-demo verify-audit fast-forward fault-inject partition-on partition-off docker-up docker-down download-cmapss

test: test-python test-frontend

test-python:
	$(PYTHON) -m pytest -v

test-prototype:
	$(PYTHON) -m pytest tests/prototype -v

test-fl:
	$(PYTHON) -m pytest src/fl_pipeline/test_fl.py -v

test-sensors:
	$(PYTHON) -m pytest tests/sensors -v

test-edge:
	$(PYTHON) -m pytest tests/edge -v

test-verticals:
	$(PYTHON) -m pytest tests/fl_verticals -v

test-transport:
	$(PYTHON) -m pytest tests/fl_transport -v

test-security:
	$(PYTHON) -m pytest tests/security -v

test-frontend:
	npm test
	node --import tsx --test src/views/amravati/graph.test.mjs

bench-all:
	$(PYTHON) -m src.fl_pipeline.run_all_verticals

fl-run:
	$(PYTHON) platform/orchestrator.py start --vertical energy --rounds 5 --algorithm fedavg

gen-certs:
	$(PYTHON) scripts/generate_certs.py

attack-demo:
	$(PYTHON) scripts/attack_demo.py

verify-audit:
	$(PYTHON) -m security.audit verify --path platform/data/audit_log.jsonl

lint:
	npm run lint

build:
	npm run build

sim-only:
	$(PYTHON) scripts/run_local.py --sim-only

run-local:
	$(PYTHON) scripts/run_local.py

export-onnx:
	$(PYTHON) scripts/export_onnx.py

fast-forward:
	$(PYTHON) -m sensors.runner --vertical all-fast-forward --duration 3600

fault-inject:
	$(PYTHON) -m sensors.control inject --vertical industrial --node-id IND-AMR-TEX01 --device-id MTR-TEX-01 --fault bearing_wear --duration 30

partition-on:
	$(PYTHON) -m sensors.control partition --node-id NR --state on

partition-off:
	$(PYTHON) -m sensors.control partition --node-id NR --state off

docker-up:
	docker compose -f deploy/docker-compose.yml up -d

docker-down:
	docker compose -f deploy/docker-compose.yml down

download-cmapss:
	$(PYTHON) scripts/download_cmapss.py

export-api-docs:
	$(PYTHON) scripts/export_api_docs.py

test-control-plane:
	$(PYTHON) -m pytest tests/control_plane -v

test-e2e:
	$(PYTHON) -m pytest tests/e2e -v

demo:
	$(PYTHON) scripts/demo.py

demo-offline:
	$(PYTHON) scripts/demo.py --offline

demo-scenario:
	$(PYTHON) scripts/demo_scenario.py --mode 2min

demo-scenario-5min:
	$(PYTHON) scripts/demo_scenario.py --mode 5min

scale-test:
	$(PYTHON) scripts/scale_load_test.py
