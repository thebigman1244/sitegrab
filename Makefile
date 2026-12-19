PY ?= python3

.PHONY: help install dev test lint fmt build clean smoke e2e

help:
	@echo "install   install the package with browser and dev extras"
	@echo "test      run the test suite"
	@echo "lint      ruff"
	@echo "build     sdist + wheel into dist/"
	@echo "smoke     grab a local fixture page with a real browser"
	@echo "clean     remove build output and caches"

install:
	$(PY) -m pip install -e ".[render,media]"
	$(PY) -m playwright install chromium

dev:
	$(PY) -m pip install -e ".[dev,render]"
	$(PY) -m playwright install chromium

test:
	$(PY) -m pytest

lint:
	$(PY) -m ruff check .

fmt:
	$(PY) -m ruff format .

build:
	$(PY) -m build

smoke:
	$(PY) tests/render_smoke.py

e2e:
	$(PY) -m pytest tests/test_e2e.py -v

clean:
	rm -rf build dist .pytest_cache .ruff_cache *.egg-info
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
