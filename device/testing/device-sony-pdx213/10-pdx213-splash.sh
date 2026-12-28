#!/bin/sh
# Nura starts Plymouth on the boot console before running /hooks. The Lena
# panel can stay black on that console even while DRM reports successful flips.
# Take over a fresh VT before Nura prompts for an encrypted root, then let its
# normal messages, root handoff and greeter shutdown use the same daemon.
[ -c /dev/tty2 ] && [ -r /sys/class/graphics/fb0/name ] || exit 0
[ "$(cat /sys/class/graphics/fb0/name)" = msmdrmfb ] || exit 0
plymouth --ping 2>/dev/null || exit 0
/bin/busybox timeout 3 plymouth quit || exit 0

# Give fbcon an actual off/on transition before Plymouth becomes DRM master.
# Do not touch the user's brightness setting or the hardware power rails.
blank=/sys/class/graphics/fb0/blank
if [ -w "$blank" ]; then
	echo 4 > "$blank"
	echo 0 > "$blank"
fi

if /bin/busybox chvt 2 && plymouthd --mode=boot --tty=/dev/tty2 \
		--no-boot-log --ignore-serial-consoles --graphical-boot; then
	plymouth show-splash
else
	/bin/busybox chvt 1
	plymouthd --mode=boot --attach-to-session && plymouth show-splash
fi
