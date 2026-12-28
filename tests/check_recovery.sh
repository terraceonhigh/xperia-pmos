#!/bin/sh
# Exercise the actual patched driver functions without crashing a live modem.
# Pass the path to a patched Linux 7.4 source tree.
set -eu
kernel=${1:?pass the patched kernel source directory}
glink="$kernel/drivers/rpmsg/qcom_glink_native.c"
qrtr="$kernel/net/qrtr/ns.c"
test -r "$glink" && test -r "$qrtr"
work=$(mktemp -d)
trap 'rm -f "$work/recovery.c" "$work/recovery"; rmdir "$work"' EXIT

{
	cat "$(dirname "$0")/recovery_stubs.h"
	sed -n '/^static int qcom_glink_tx(/,/^}/p' "$glink"
	sed -n '/^void qcom_glink_native_remove(/,/^}/p' "$glink"
	sed -n '/^static int announce_servers(/,/^}/p' "$qrtr"
	cat "$(dirname "$0")/recovery_cases.c"
} > "$work/recovery.c"
${CC:-cc} -Wall -Werror "$work/recovery.c" -o "$work/recovery"
timeout 5 "$work/recovery"
