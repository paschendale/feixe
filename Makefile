# Alvos de desenvolvimento do Feixe. Python mínimo do plugin é 3.9 (QGIS 3.22); o venv local serve só para lint e testes.
VENV ?= .venv
PY ?= $(VENV)/bin/python
QGIS_PLUGINS ?= $(HOME)/Library/Application\ Support/QGIS/QGIS3/profiles/default/python/plugins
VERSAO := $(shell sed -n 's/^version=//p' feixe/metadata.txt)

.PHONY: setup lint fmt test test-db web web-dev ambiente-dev deploy-local zip clean

setup:
	python3 -m venv $(VENV)
	$(PY) -m pip install -q --upgrade pip ruff pytest psycopg2-binary
	cd web && pnpm install --frozen-lockfile || pnpm install

lint:
	$(VENV)/bin/ruff check .
	$(VENV)/bin/ruff format --check .

fmt:
	$(VENV)/bin/ruff check --fix .
	$(VENV)/bin/ruff format .

test:
	$(PY) -m pytest

# Testes contra os bancos de dev (leem FEIXE_CCAR e FEIXE_GGC do .dev.env). psycopg2-binary só no venv de dev.
test-db:
	$(PY) -m pytest -m db

web:
	cd web && pnpm build

web-dev:
	cd web && pnpm dev

ambiente-dev:
	python3 scripts/dev/ambiente_dev.py feixe/ambiente.json

# Liga o plugin ao checkout e reconstrói o painel (feixe/web/dist), que o QGIS serve como está no disco.
deploy-local: ambiente-dev web
	mkdir -p $(QGIS_PLUGINS)
	rm -rf $(QGIS_PLUGINS)/feixe
	ln -s $(CURDIR)/feixe $(QGIS_PLUGINS)/feixe
	@echo "feixe -> $(QGIS_PLUGINS)/feixe (reinicie o QGIS ou use o Plugin Reloader)"

zip: web ambiente-dev
	rm -f dist/feixe-$(VERSAO).zip
	mkdir -p dist
	cd . && zip -qr dist/feixe-$(VERSAO).zip feixe -x "*/__pycache__/*" "*.pyc"
	@echo dist/feixe-$(VERSAO).zip

clean:
	rm -rf dist feixe/web/dist web/node_modules
