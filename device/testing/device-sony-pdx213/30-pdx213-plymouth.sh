#!/bin/sh
# The busybox initramfs doesn't run systemd's plymouth-switch-root.service.
# Give plymouthd the mounted root before switch_root discards its plugins.
if plymouth --ping 2>/dev/null; then
	/bin/busybox timeout 3 plymouth update-root-fs --new-root-dir=/sysroot || \
		echo "pdx213: Plymouth root handoff failed" >&2
fi
