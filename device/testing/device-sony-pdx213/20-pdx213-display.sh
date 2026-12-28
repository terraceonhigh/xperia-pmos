#!/bin/sh
# Development only. Sample the panel before the compositor changes its state.
# Avoid actual_brightness, which sends a DSI read command to this panel.
{
	for path in /proc/uptime /sys/class/tty/tty0/active \
		/sys/class/drm/card*-DSI-*/enabled /sys/class/drm/card*-DSI-*/dpms \
		/sys/class/backlight/*/brightness /sys/class/backlight/*/bl_power; do
		if [ -r "$path" ]; then
			printf '%s ' "$path"
			cat "$path"
		fi
	done
} > /run/pdx213-display.log
