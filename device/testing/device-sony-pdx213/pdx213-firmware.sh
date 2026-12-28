#!/bin/sh
# Run after msm-firmware-loader, before udev starts the remote processors.
# Only add links under the loader's tmpfs. Leave stock partitions untouched.
set -eu
base=${1:-/run/msm-firmware-loader}
target="$base/target"
board="$target/qcom/sm6350/sony/pdx213"

# The generic loader guesses the prefix from the first firmware-name in
# the tree. On this board that can be the unqualified Bluetooth filename.
if [ ! -L "$board" ]; then
	mkdir -p "$board"
	# Keep split .mdt/.bNN files beside their .mbn aliases. Avoid creating
	# another symlink back to the whole tree when the loader missed the prefix.
	for file in "$target"/*; do
		[ -f "$file" ] || continue
		name=${file##*/}
		[ -e "$board/$name" ] || ln -s "$file" "$board/$name"
	done
fi

# The generic loader links individual files. tqftpserv also needs the
# modem_pr directory (including mcfg/configs) alongside modem.mbn.
for partition in "$base"/mnt/modem "$base"/mnt/modem_[ab]; do
	[ -d "$partition" ] || continue
	for directory in "$partition/image/modem_pr" "$partition/modem_pr"; do
		if [ -d "$directory" ] && [ ! -e "$board/modem_pr" ]; then
			ln -s "$directory" "$board/modem_pr"
		fi
	done
done

for name in adsp.mbn cdsp.mbn modem.mbn wlanmdsp.mbn modem_pr/mcfg/configs; do
	if [ ! -e "$board/$name" ]; then
		echo "pdx213: missing $name on the active firmware partitions" >&2
	fi
done
