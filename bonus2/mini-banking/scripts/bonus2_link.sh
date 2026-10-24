#!/usr/bin/env bash
# Per-peer-port inter-VM packet loss. Does not touch SSH or Bonus1 ports.
# Run on BOTH VMs with their opposite peer IP, then restore on BOTH VMs.
set -euo pipefail
if [[ $# -ne 2 || ( "$1" != block && "$1" != restore ) ]]; then
  echo 'Usage: bash scripts/bonus2_link.sh block|restore PEER_IPV4' >&2
  exit 2
fi
mode="$1"; peer="$2"; port=5101
if ! [[ "$peer" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo 'Invalid peer IPv4' >&2; exit 2
fi
command -v iptables >/dev/null || { echo 'iptables not installed; no rules changed' >&2; exit 1; }
# Scope uniquely identified lab rules so removal cannot touch unrelated rules.
tag='BONUS2_PARTITION_LAB_ONLY'
# INPUT: packets arriving from other node to local peer port
# OUTPUT: connection attempts to other node's peer port
input=(-s "$peer" -p tcp --dport "$port" -m comment --comment "$tag" -j DROP)
output=(-d "$peer" -p tcp --dport "$port" -m comment --comment "$tag" -j DROP)
if [[ "$mode" == block ]]; then
  sudo iptables -C INPUT "${input[@]}" 2>/dev/null || sudo iptables -I INPUT 1 "${input[@]}"
  sudo iptables -C OUTPUT "${output[@]}" 2>/dev/null || sudo iptables -I OUTPUT 1 "${output[@]}"
  echo "PARTITION BLOCKED: peer=$peer tcp_port=$port. SSH/Bonus1 ports unaffected."
else
  if sudo iptables -C INPUT "${input[@]}" 2>/dev/null; then
    sudo iptables -D INPUT "${input[@]}"
  fi
  if sudo iptables -C OUTPUT "${output[@]}" 2>/dev/null; then
    sudo iptables -D OUTPUT "${output[@]}"
  fi
  echo "PARTITION RESTORED: peer=$peer tcp_port=$port"
fi
