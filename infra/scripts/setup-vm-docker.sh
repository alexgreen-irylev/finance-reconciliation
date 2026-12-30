#!/usr/bin/env bash
set -euo pipefail

echo "Installing Docker Engine and Docker Compose v2 on Ubuntu..."
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2

echo "Enabling and starting Docker service..."
sudo systemctl enable --now docker

echo "Adding ${USER} to the docker group..."
sudo usermod -aG docker "${USER}"

echo ""
echo "Docker setup complete. Re-login (or run 'newgrp docker'), then start Kafka:"
echo "  cd ~/finance-reconciliation/infra && docker compose up -d"
