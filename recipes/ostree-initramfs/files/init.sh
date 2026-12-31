#!/bin/sh
set -eu

log_info() { echo "$0[$$]: $*" >&2; }
log_error() { echo "$0[$$]: ERROR $*" >&2; }

do_mount_fs() {
  log_info "mounting FS: $*"
  [ -e /proc/filesystems ] && { grep -q "$1" /proc/filesystems || { log_error "Unknown filesystem"; return 1; } }
  [ -d "$2" ] || mkdir -p "$2"
  [ -e /proc/mounts ] && { grep -q -e "^$1 $2 $1" /proc/mounts && { log_info "$2 ($1) already mounted"; return 0; } }
  mount -t "$1" "$1" "$2"
}

bail_out() {
  log_error "$@"
  log_info "Rebooting..."
  #exec reboot -f
  exec sh
}

get_ostree_sysroot() {
  # shellcheck disable=SC2013
  for opt in $(cat /proc/cmdline); do
    arg=$(echo "$opt" | cut -d'=' -f1)
    if [ "$arg" = "ostree_root" ]; then
      echo "$opt" | cut -d'=' -f2-
      return
    fi
  done
  echo "LABEL=otaroot"
}

wait_for_sysroot_device() {
  attempts=0
  while [ "$attempts" -lt 100 ]; do
    case "$ostree_sysroot" in
      LABEL=*|UUID=*) device=$(findfs "$ostree_sysroot" 2>/dev/null || true) ;;
      *) device="$ostree_sysroot" ;;
    esac
    if [ -n "$device" ] && [ -b "$device" ]; then
      echo "$device"
      return 0
    fi
    attempts=$((attempts + 1))
    usleep 100000
  done
  return 1
}

export PATH=/sbin:/usr/sbin:/bin:/usr/bin:/usr/lib/ostree

log_info "Starting OSTree initrd script"

do_mount_fs proc /proc
do_mount_fs sysfs /sys
do_mount_fs devtmpfs /dev
do_mount_fs devpts /dev/pts
do_mount_fs tmpfs /dev/shm
do_mount_fs tmpfs /run

# check if smack is active (and if so, mount smackfs)
grep -q smackfs /proc/filesystems && {
  do_mount_fs smackfs /sys/fs/smackfs

  # adjust current label and network label
  echo System >/proc/self/attr/current
  echo System >/sys/fs/smackfs/ambient
}

mkdir -p /sysroot
ostree_sysroot=$(get_ostree_sysroot)

# SD cards and other boot media can enumerate after the initramfs starts.
sysroot_device=$(wait_for_sysroot_device) || bail_out "Unable to find $ostree_sysroot"
log_info "Mounting $ostree_sysroot ($sysroot_device) on /sysroot"
mount "$sysroot_device" /sysroot || {
  log_info "Mounting $ostree_sysroot failed, waiting 5s for the device to be available..."
  sleep 5
  mount "$sysroot_device" /sysroot || bail_out "Unable to mount $ostree_sysroot as physical sysroot"
}

ostree-prepare-root /sysroot

log_info "Switching to rootfs"
# shellcheck disable=SC2093
exec switch_root /sysroot /sbin/init

bail_out "Failed to switch_root to $ostree_sysroot"