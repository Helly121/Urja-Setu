PYTHON ?= python

.PHONY: test test-fl test-sensors test-frontend lint build sim-only fast-forward fault-inject docker-up docker-down download-cmapss

test: test-fl test-sensors test-frontend

test-fl:
	$(PYTHON) -m pytest src/fl_pipeline/test_fl.py -v

test-sensors:
	$(PYTHON) -m pytest tests/sensors -v

test-frontend:
	npm test

lint:
	npm run lint

build:
	npm run build

sim-only:
	$(PYTHON) scripts/run_local.py --sim-only

fast-forward:
	$(PYTHON) -m sensors.runner --vertical all-fast-forward --duration 3600

fault-inject:
	$(PYTHON) -m sensors.control inject --vertical industrial --node-id IND-AMR-TEX01 --device-id MTR-TEX-01 --fault bearing_wear --duration 30

docker-up:
	docker compose -f deploy/docker-compose.yml up -d

docker-down:
	docker compose -f deploy/docker-compose.yml down

download-cmapss:
	$(PYTHON) scripts/download_cmapss.py
