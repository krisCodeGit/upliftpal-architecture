#!/usr/bin/env bash
set -euo pipefail

echo "[upliftpal] Updating apt package index..."
sudo apt-get update

echo "[upliftpal] Installing base runtime and image libraries..."
sudo apt-get install -y \
  python3-pip \
  python3-venv \
  git \
  nginx \
  libjpeg-dev \
  zlib1g-dev \
  libpng-dev

echo "[upliftpal] Ubuntu package setup complete."
