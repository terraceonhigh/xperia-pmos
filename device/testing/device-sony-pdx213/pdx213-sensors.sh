#!/bin/sh
# Present Sony's read-only calibration to sensorspd through the FastRPC sandbox.
set -eu
base=${1:-/run/msm-firmware-loader/hexagonrpc}
dest=${2:-/run/pdx213-sensors}
soc=${3:-/sys/devices/soc0}

test -s "$base/sensors/sns_reg.conf"
orientation="$base/sensors/registry/bmi26x_0_platform.orient"
# Sony groups several hardware stages under the same BMI26x orientation.
# Select the matching configuration group without rewriting factory data.
axes=$(grep -oE '[+-][xyz]' "$orientation" | head -n 3 | tr -d '\n')
case "$axes" in
	+y-x+z) stage=PP ;;
	+x+y+z) stage=unknown ;;
	*) echo "pdx213: unrecognized accelerometer calibration" >&2; exit 1 ;;
esac

mkdir -p "$dest/sensors" "$dest/socinfo"
for part in dsp acdb; do
	ln -sfn "$base/$part" "$dest/$part"
done
for part in config registry; do
	ln -sfn "$base/sensors/$part" "$dest/sensors/$part"
done
for part in soc_id revision; do
	cat "$soc/$part" > "$dest/socinfo/$part"
done
# SM6350 QRD 1.0, subtype 0. Mainline lacks the vendor soc0 attributes.
echo QRD > "$dest/socinfo/hw_platform"
echo QRD > "$dest/socinfo/platform_subtype"
echo 0 > "$dest/socinfo/platform_subtype_id"
echo 65536 > "$dest/socinfo/platform_version"
echo "$stage" > "$dest/socinfo/stage_id"

# No Android property service on Nura. Keep file lookups inside the mapped soc0.
sed -e '/^property=/d' \
	-e 's@/sys/devices/platform/HardwareInfo/stage_id@/sys/devices/soc0/stage_id@' \
	"$base/sensors/sns_reg.conf" > "$dest/sensors/sns_reg.conf"
