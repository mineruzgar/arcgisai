#!/usr/bin/env bash
# ArcGIS AI API — systemd kurulum betiği (Linux sunucu)
set -euo pipefail

INSTALL_DIR="${INSTALL_DIR:-/opt/arcgisai}"
SERVICE_USER="${SERVICE_USER:-arcgisai}"
SERVICE_NAME="arcgisai-api"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Bu betik root olarak çalıştırılmalı: sudo $0" >&2
  exit 1
fi

if [[ ! -f "${REPO_ROOT}/api_server.py" ]]; then
  echo "api_server.py bulunamadı. Betiği proje kökünden çalıştırın." >&2
  exit 1
fi

echo "==> Sistem kullanıcısı: ${SERVICE_USER}"
if ! id "${SERVICE_USER}" &>/dev/null; then
  useradd --system --home-dir "${INSTALL_DIR}" --shell /usr/sbin/nologin "${SERVICE_USER}"
fi

echo "==> Uygulama dizini: ${INSTALL_DIR}"
mkdir -p "${INSTALL_DIR}"
rsync -a --delete \
  --exclude '.venv' \
  --exclude 'node_modules' \
  --exclude 'desktop/node_modules' \
  --exclude 'desktop/dist' \
  --exclude '.git' \
  --exclude '__pycache__' \
  --exclude '.env' \
  "${REPO_ROOT}/" "${INSTALL_DIR}/"

chown -R "${SERVICE_USER}:${SERVICE_USER}" "${INSTALL_DIR}"

if [[ ! -f "${INSTALL_DIR}/.env" ]]; then
  echo "==> .env yok — .env.example kopyalanıyor"
  cp "${INSTALL_DIR}/.env.example" "${INSTALL_DIR}/.env"
  chown "${SERVICE_USER}:${SERVICE_USER}" "${INSTALL_DIR}/.env"
  echo "    ${INSTALL_DIR}/.env dosyasını düzenleyip servisi yeniden başlatın."
fi

echo "==> Python sanal ortamı"
if [[ ! -x "${INSTALL_DIR}/.venv/bin/python" ]]; then
  python3 -m venv "${INSTALL_DIR}/.venv"
fi
sudo -u "${SERVICE_USER}" "${INSTALL_DIR}/.venv/bin/pip" install --upgrade pip
sudo -u "${SERVICE_USER}" "${INSTALL_DIR}/.venv/bin/pip" install -r "${INSTALL_DIR}/requirements.txt"

echo "==> systemd birimi"
sed \
  -e "s|/opt/arcgisai|${INSTALL_DIR}|g" \
  -e "s|User=arcgisai|User=${SERVICE_USER}|g" \
  -e "s|Group=arcgisai|Group=${SERVICE_USER}|g" \
  "${SCRIPT_DIR}/arcgisai-api.service" > "/etc/systemd/system/${SERVICE_NAME}.service"

systemctl daemon-reload
systemctl enable "${SERVICE_NAME}"

echo ""
echo "Kurulum tamamlandı."
echo "  1) ${INSTALL_DIR}/.env dosyasını düzenleyin (DB, ArcGIS, API anahtarları)"
echo "  2) sudo systemctl start ${SERVICE_NAME}"
echo "  3) sudo systemctl status ${SERVICE_NAME}"
echo "  4) curl http://$(hostname -I | awk '{print $1}'):8765/api/health"
echo ""
echo "Günlük: journalctl -u ${SERVICE_NAME} -f"
