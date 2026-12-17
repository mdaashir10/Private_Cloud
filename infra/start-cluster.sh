#!/usr/bin/env bash
# Start the k3s lab VMs in order, waiting for each to accept SSH.
set -euo pipefail

VIRSH="sudo virsh"   # change to "virsh -c qemu:///system" once your user is in the libvirt group
TIMEOUT=240          # seconds to wait for each VM
ORDER=(k3s-cp k3s-w1 k3s-w2)
declare -A IPS=( [k3s-cp]=192.168.150.10 [k3s-w1]=192.168.150.11 [k3s-w2]=192.168.150.12 )

wait_ssh() {
  local ip=$1 t=0
  until ssh -o BatchMode=yes -o ConnectTimeout=3 -o StrictHostKeyChecking=accept-new ubuntu@"$ip" true 2>/dev/null; do
    sleep 5; t=$((t+5))
    if [ "$t" -ge "$TIMEOUT" ]; then echo "TIMEOUT waiting for $ip" >&2; return 1; fi
  done
}

for vm in "${ORDER[@]}"; do
  if [ "$($VIRSH domstate "$vm")" = "running" ]; then
    echo "$vm already running"
  else
    echo "starting $vm"; $VIRSH start "$vm"
  fi
  wait_ssh "${IPS[$vm]}"
  echo "$vm is up"
done
echo "cluster VMs are up"
