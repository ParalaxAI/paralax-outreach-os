#!/bin/sh
# One-time preparation of a fresh Ubuntu 24.04 server for Paralax (run as root). Safe to run again.
#   - system updates and automatic security updates
#   - Docker Engine + compose plugin
#   - firewall: SSH, HTTP, HTTPS only
#   - a 2 GB swap file (safety net on a 4 GB server)
#   - a "paralax" user that can run Docker, with root's SSH keys
# Then: su - paralax, clone the repo, run deploy/server/make-env.sh (see README.md).
set -eu

if [ "$(id -u)" -ne 0 ]; then echo "run as root" >&2; exit 1; fi
export DEBIAN_FRONTEND=noninteractive

echo "== updates"
apt-get update -q
apt-get -y -q upgrade
apt-get -y -q install ca-certificates curl git ufw unattended-upgrades
dpkg-reconfigure -f noninteractive unattended-upgrades

echo "== docker"
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com -o /tmp/get-docker.sh
  sh /tmp/get-docker.sh
  rm -f /tmp/get-docker.sh
fi
systemctl enable --now docker

echo "== firewall"
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

echo "== swap"
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
sysctl -w vm.swappiness=10 >/dev/null
grep -q '^vm.swappiness' /etc/sysctl.conf || echo 'vm.swappiness=10' >> /etc/sysctl.conf

echo "== app user"
if ! id paralax >/dev/null 2>&1; then
  adduser --disabled-password --gecos "" paralax
fi
usermod -aG docker paralax
mkdir -p /home/paralax/.ssh
if [ -f /root/.ssh/authorized_keys ]; then
  cp /root/.ssh/authorized_keys /home/paralax/.ssh/authorized_keys
fi
chown -R paralax:paralax /home/paralax/.ssh
chmod 700 /home/paralax/.ssh
chmod 600 /home/paralax/.ssh/authorized_keys 2>/dev/null || true

echo "== SSH: keys only"
sed -i 's/^#\?PasswordAuthentication .*/PasswordAuthentication no/' /etc/ssh/sshd_config
systemctl reload ssh 2>/dev/null || systemctl reload sshd 2>/dev/null || true

echo "done: docker $(docker --version | cut -d' ' -f3 | tr -d ,), swap $(swapon --show --noheadings | awk '{print $3}'), firewall on"
