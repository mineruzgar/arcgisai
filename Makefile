# ArcGIS AI — geliştirme komutları
# Kullanım: make dev | make install | make api | make help

.PHONY: help install dev api desktop postgis stop health test

ifeq ($(OS),Windows_NT)
	PYTHON := .venv/Scripts/python.exe
	PIP    := .venv/Scripts/pip.exe
	VENV   := python -m venv .venv
else
	PYTHON := .venv/bin/python3
	PIP    := .venv/bin/pip
	VENV   := python3 -m venv .venv
endif

help:
	@echo.
	@echo  ArcGIS AI — Makefile
	@echo  ==================
	@echo  make install   Sanal ortam + pip + npm kurulumu
	@echo  make dev       PostGIS (varsa) + masaustu uygulama (API dahil)
	@echo  make api       Yalnizca FastAPI sunucusu (port 8765)
	@echo  make desktop   Yalnizca Electron (yerel API'yi kendisi baslatir)
	@echo  make postgis   Docker PostGIS container
	@echo  make stop      8765 portundaki API surecini durdur
	@echo  make health    API saglik kontrolu
	@echo  make test      pytest
	@echo.

install: .venv
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements.txt
	cd desktop && npm install
	@echo Kurulum tamam.

.venv:
	$(VENV)

dev: postgis desktop

desktop:
	cd desktop && npm run dev

api: .venv
	$(PYTHON) -m api_server

postgis:
	-docker compose up -d

stop:
ifeq ($(OS),Windows_NT)
	@powershell -NoProfile -Command "$$c = Get-NetTCPConnection -LocalPort 8765 -ErrorAction SilentlyContinue; if ($$c) { $$c | ForEach-Object { Stop-Process -Id $$_.OwningProcess -Force -ErrorAction SilentlyContinue }; Write-Host 'API durduruldu.' } else { Write-Host '8765 portunda surec yok.' }"
else
	@-lsof -ti:8765 | xargs kill -9 2>/dev/null || true
	@echo API durduruldu veya zaten kapali.
endif

health:
ifeq ($(OS),Windows_NT)
	@powershell -NoProfile -Command "try { (Invoke-WebRequest -Uri http://127.0.0.1:8765/api/health -UseBasicParsing -TimeoutSec 3).Content } catch { Write-Host 'API yanit vermiyor.'; exit 1 }"
else
	@curl -sf http://127.0.0.1:8765/api/health || (echo "API yanit vermiyor." && exit 1)
endif

test: .venv
	$(PYTHON) -m pytest tests/ -q
