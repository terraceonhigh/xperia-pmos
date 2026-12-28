#!/bin/sh
# Run from a terminal on the phone or its USB serial console.
# Avoid subscriber IDs, network names, serial numbers and raw kernel logs.

echo "System"
uname -r
grep '^PRETTY_NAME=' /etc/os-release
findmnt -no SOURCE,FSTYPE,UUID /
awk '/^P:(device-sony-pdx213|linux-sony-pdx213|ta-service-pdx213|firmware-sony-pdx213)$/ {
	package = substr($0, 3)
} /^V:/ && package {
	print package, substr($0, 3)
	package = ""
}' /lib/apk/db/installed
df -h / | tail -1
printf 'Uptime in seconds: '
cut -d. -f1 /proc/uptime
for unit in msm-firmware-loader ta-service-pdx213 rmtfs tqftpserv msm-modem-uim-selection \
	ModemManager qbootctl hexagonrpcd-adsp-sensorspd iio-sensor-proxy upower; do
	printf '%s ' "$unit"
	systemctl is-active "$unit"
done

echo "Remote processors"
for path in /sys/class/remoteproc/remoteproc*; do
	[ -r "$path/name" ] || continue
	printf '%s %s\n' "$(cat "$path/name")" "$(cat "$path/state")"
	if [ -r "$path/recovery" ]; then
		printf '  recovery %s\n' "$(cat "$path/recovery")"
	fi
done

# Report only event categories. Raw logs may contain subscriber or device IDs.
echo "Previous boot"
if [ "$(id -u)" -eq 0 ]; then
	journalctl -k -b -1 --no-pager -o short-monotonic 2>/dev/null |
	awk '
		/Task starvation: uim_2/ { print $1, $2, "modem UIM watchdog" }
		/remoteproc.*recovering / { print $1, $2, "recovery started" }
		/recovery: subdevices stopped/ { print $1, $2, "subdevices stopped" }
		/recovery: requesting PAS shutdown/ { print $1, $2, "PAS shutdown requested" }
		/recovery: PAS shutdown returned/ { print $1, $2, "PAS shutdown returned", $NF }
		/recovery: unpreparing subdevices/ { print $1, $2, "subdevice cleanup" }
		/recovery: requesting firmware/ { print $1, $2, "firmware requested" }
		/recovery: restarting firmware/ { print $1, $2, "firmware restart" }
		/Kernel panic/ { print $1, $2, "kernel panic" }
	' | tail -15
else
	echo "Run sudo pdx213-check for previous boot events."
fi

echo "Firmware"
board=/run/msm-firmware-loader/target/qcom/sm6350/sony/pdx213
for file in adsp.mbn cdsp.mbn modem.mbn wlanmdsp.mbn modem_pr/mcfg/configs; do
	if [ -e "$board/$file" ]; then
		echo "$file present"
	else
		echo "$file missing or inaccessible"
	fi
done

echo "Interfaces"
ls /sys/class/net
ls /sys/class/bluetooth 2>/dev/null
ls /sys/class/nfc 2>/dev/null
grep -h -E 'pm8xxx_vib_ffmemless|s6sy761' /sys/class/input/input*/name
systemctl --user is-active feedbackd
for supply in /sys/class/power_supply/*; do
	[ -r "$supply/status" ] || continue
	printf '%s %s\n' "${supply##*/}" "$(cat "$supply/status")"
done

echo "Sensors and battery"
busctl --system --no-pager introspect net.hadess.SensorProxy /net/hadess/SensorProxy \
	| grep -E 'HasAccelerometer|HasAmbientLight|HasProximity'
grep -E '^POWER_SUPPLY_(STATUS|CAPACITY|VOLTAGE_NOW|CURRENT_NOW)=' \
	/sys/class/power_supply/qcom_qg/uevent

echo "Camera interfaces"
found=no
for node in /sys/class/video4linux/*; do
	[ -r "$node/name" ] || continue
	printf '%s %s\n' "${node##*/}" "$(cat "$node/name")"
	found=yes
done
[ "$found" = yes ] || echo "No V4L2 devices registered"

echo "Audio"
cat /proc/asound/cards /proc/asound/pcm
alsaucm listcards
if command -v pactl >/dev/null; then
	pactl info | grep '^Server Name:'
	pactl list short cards | grep 'platform-sound'
	pactl list short sinks | grep -E 'platform-sound|auto_null'
fi
