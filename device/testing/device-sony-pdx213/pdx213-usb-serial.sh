#!/bin/sh
# Development images only. Keep Nura's USB mode service in control.
set -eu
[ ! -e /etc/pdx213-use-nura-usb ] || exit 0
cd /sys/kernel/config/usb_gadget

case "$1" in
	prepare)
		# Otherwise the initramfs NCM gadget looks like the requested
		# developer mode and usb-signaller never runs its mode service.
		if [ -f g1/UDC ] && [ -n "$(cat g1/UDC)" ]; then
			echo "" > g1/UDC
		fi
		exit 0
		;;
	usb-signaller-developer-mode|usb-signaller-tethering-mode) primary=ncm.usb0 ;;
	usb-signaller-mtp-mode) primary=ffs.mtp ;;
	*) exit 1 ;;
esac

cd "${1%-mode}"
config=configs/c.1
[ -L "$config/$primary" ] || exit 1
modprobe usb_f_acm

# The manager binds NCM before starting its service, but binds MTP only
# after umtprd has prepared FunctionFS. Never bind MTP ahead of the daemon.
controller=$(cat UDC)
if [ -n "$controller" ]; then
	echo "" > UDC
	trap 'echo "$controller" > UDC' EXIT
fi

# Composite device using interface association descriptors. Leave the first
# function intact so usb-signaller can still determine the selected mode.
echo 0xef > bDeviceClass
echo 0x02 > bDeviceSubClass
echo 0x01 > bDeviceProtocol
echo pdx213-dev > strings/0x409/serialnumber
mkdir -p functions/acm.usb0
if [ ! -L "$config/acm.usb0" ]; then
	ln -s "$PWD/functions/acm.usb0" "$config/"
fi
if [ -n "$controller" ]; then
	echo "$controller" > UDC
	trap - EXIT
fi
systemctl --no-block start serial-getty@ttyGS0.service
