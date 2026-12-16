#!/usr/bin/env bash
# EC2 first-boot script (template; 07-ec2.sh fills __COMPOSE_VERSION__). Installs Docker and the compose plugin only.
# The compose file, Caddyfile and bge-m3 download are H-02.
set -euxo pipefail

dnf install -y docker
systemctl enable --now docker

plugin_dir=/usr/local/lib/docker/cli-plugins
mkdir -p "$plugin_dir"
base="https://github.com/docker/compose/releases/download/__COMPOSE_VERSION__"
curl -fsSL "$base/docker-compose-linux-x86_64" -o "$plugin_dir/docker-compose"
curl -fsSL "$base/docker-compose-linux-x86_64.sha256" -o /tmp/compose.sha256
(cd "$plugin_dir" && echo "$(cut -d' ' -f1 /tmp/compose.sha256)  docker-compose" | sha256sum -c -)
chmod +x "$plugin_dir/docker-compose"

mkdir -p /opt/covlens/models
