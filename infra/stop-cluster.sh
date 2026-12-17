#!/usr/bin/env bash
# Cleanly stop the k3s lab VMs: workers first, control plane last. Never forces.
set -uo pipefail

VIRSH="sudo virsh"   # change to "virsh -c qemu:///system" once your user is in the libvirt group
TIMEOUT=120
ORDER=(k3s-w2 k3s-w1 k3s-cp)

for vm in "${ORDER[@]}"; do
  if [ "$($VIRSH domstate "$vm")" = "shut off" ]; then echo "$vm already off"; continue; fi
  echo "stopping $vm"; $VIRSH shutdown "$vm"
  t=0
  until [ "$($VIRSH domstate "$vm")" = "shut off" ]; do
    sleep 3; t=$((t+3))
    if [ "$t" -ge "$TIMEOUT" ]; then
      echo "WARNING: $vm did not stop within ${TIMEOUT}s; not forcing. Inspect: $VIRSH console $vm" >&2
      break
    fi
  done
  echo "$vm: $($VIRSH domstate "$vm")"
done
