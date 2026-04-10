#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
VENV_DIR="${VENV_DIR:-${APP_ROOT}/.venv}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
PACKAGES_ONLY=0
SKIP_DB_INIT=0

if [[ "$(id -u)" -eq 0 ]]; then
  SUDO=""
else
  SUDO="sudo"
fi

info() {
  echo "[upliftpal-architecture] $*"
}

warn() {
  echo "[upliftpal-architecture][warn] $*" >&2
}

usage() {
  cat <<EOF
Usage: $(basename "$0") [--packages-only] [--skip-db-init]

Bootstrap an Ubuntu host for the sanitized UpliftPal architecture reference.

Options:
  --packages-only   Install apt packages only, then exit
  --skip-db-init    Skip 'python manage.py init-db'
  -h, --help        Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --packages-only)
      PACKAGES_ONLY=1
      shift
      ;;
    --skip-db-init)
      SKIP_DB_INIT=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      warn "Unknown argument: $1"
      usage
      exit 1
      ;;
  esac
done

info "App root: ${APP_ROOT}"
info "Using virtualenv: ${VENV_DIR}"

info "Updating apt package index..."
${SUDO} apt-get update

info "Installing Ubuntu packages needed for the reference service..."
${SUDO} apt-get install -y \
  ca-certificates \
  curl \
  git \
  nginx \
  sqlite3 \
  python3 \
  python3-pip \
  python3-venv \
  python3-dev \
  build-essential \
  libssl-dev \
  libffi-dev

info "Ubuntu package setup complete."

if [[ "${PACKAGES_ONLY}" -eq 1 ]]; then
  info "--packages-only requested. Exiting after apt install."
  exit 0
fi

info "Ensuring runtime directories exist..."
mkdir -p "${APP_ROOT}/instance" "${APP_ROOT}/logs"

if [[ ! -d "${VENV_DIR}" ]]; then
  info "Creating virtual environment..."
  "${PYTHON_BIN}" -m venv "${VENV_DIR}"
else
  info "Virtual environment already exists."
fi

info "Upgrading pip/setuptools/wheel..."
"${VENV_DIR}/bin/pip" install --upgrade pip setuptools wheel

info "Installing Python requirements..."
"${VENV_DIR}/bin/pip" install -r "${APP_ROOT}/requirements.txt"

if [[ ! -f "${APP_ROOT}/.env" ]]; then
  if [[ -f "${APP_ROOT}/.env.example" ]]; then
    info "Creating .env from .env.example..."
    cp "${APP_ROOT}/.env.example" "${APP_ROOT}/.env"
    chmod 600 "${APP_ROOT}/.env" || true
  else
    warn "No .env.example found, so .env was not created."
  fi
else
  info ".env already exists. Leaving it unchanged."
fi

if [[ "${SKIP_DB_INIT}" -eq 0 ]]; then
  info "Initializing SQLite database schema for local verification..."
  (
    cd "${APP_ROOT}"
    "${VENV_DIR}/bin/python" manage.py init-db
  )
else
  info "--skip-db-init requested. Skipping database initialization."
fi

cat <<EOF

[upliftpal-architecture] Bootstrap complete.

What this script set up:
- Ubuntu packages for Python, Gunicorn/Nginx support, and SQLite
- Virtualenv at: ${VENV_DIR}
- Python dependencies from requirements.txt
- Runtime folders:
  - ${APP_ROOT}/instance
  - ${APP_ROOT}/logs
- SQLite initialization via: python manage.py init-db

Next steps:
1. Review and fill in ${APP_ROOT}/.env
2. Test locally on the server:
   cd ${APP_ROOT}
   source ${VENV_DIR}/bin/activate
   flask --app manage:app run --host=0.0.0.0 --port=8000
   python -m unittest

3. Production app server command:
   cd ${APP_ROOT}
   source ${VENV_DIR}/bin/activate
   gunicorn --bind 127.0.0.1:8000 manage:app

4. Then wire production infrastructure explicitly:
   - systemd service for Gunicorn
   - Nginx reverse proxy in front of Gunicorn

Current reference persistence:
- SQLite DB file: ${APP_ROOT}/instance/upliftpal_architecture.db
- Logs directory: ${APP_ROOT}/logs
EOF
