#!/bin/sh
# PulseAudio can open MultiMedia1 before UCM enables the WCD937x route.
set -u
export LC_ALL=C

pointer() {
	awk '/^state:/ { running = ($2 == "RUNNING") }
	     /^hw_ptr[ :]/ && running && $NF ~ /^[0-9]+$/ { print $NF }' "$1" 2>/dev/null
}

stalled() {
	# PulseAudio can announce RUNNING while ALSA is still preparing.
	sleep 0.2
	# RUNNING alone is insufficient. Check both frontends over the same
	# interval. Missing counters or a stream stopping are not a stall.
	ear=$(pointer "$1/pcm0p/sub0/status")
	bottom=
	if [ "$2" = pair ]; then
		bottom=$(pointer "$1/pcm2p/sub0/status")
	fi
	sleep 0.4
	if [ -n "$ear" ] && [ "$ear" = "$(pointer "$1/pcm0p/sub0/status")" ]; then
		echo "Xperia receiver playback stalled" >&2
		return 0
	fi
	if [ -n "$bottom" ] && [ "$bottom" = "$(pointer "$1/pcm2p/sub0/status")" ]; then
		echo "Xperia loudspeaker playback stalled" >&2
		return 0
	fi
	return 1
}

check_sink() {
	while read -r index name state; do
		case "$name" in
			alsa_output.platform-sound.HiFi__Speaker[234]__sink) route=pair ;;
			alsa_output.platform-sound.HiFi__Earpiece__sink|\
			alsa_output.platform-sound.Voice_Call__Earpiece__sink) route=ear ;;
			*) continue ;;
		esac

		if [ "$state" = RUNNING ]; then
			# Ignore volume changes and events caused by our own reopen.
			[ "$running" != "$index" ] || continue
			running=$index
			card=$(awk '/ - Sony Xperia 10 III$/ { print $1; exit }' /proc/asound/cards)
			[ -n "$card" ] || continue
			path=/proc/asound/card$card
			stalled "$path" "$route" || continue
			# A call or profile change can end playback during the check.
			pactl list short sinks | awk -v id="$index" -v name="$name" '
				$1 == id && $2 == name && $NF == "RUNNING" { found = 1 }
				END { exit !found }' || continue
		else
			[ "$running" != "$index" ] || running=
			# Keep the initial idle warm-up. Never override a suspension.
			[ "$2" = new ] && [ "$state" != SUSPENDED ] || continue
		fi

		# Use the observed index, never the default or a replacement sink.
		pactl suspend-sink "$index" 1 && pactl suspend-sink "$index" 0 || continue
		if [ "$state" = RUNNING ]; then
			if stalled "$path" "$route"; then
				echo "Xperia playback still stalled after reopen" >&2
			fi
		fi
	done <<EOF
$(pactl list short sinks | awk -v id="$1" 'id == "initial" || $1 == id {print $1, $2, $NF}')
EOF
}

running=
check_sink initial new
pactl subscribe | while read -r event action on kind id; do
	[ "$kind" = sink ] || continue
	case "$action" in
		"'new'") check_sink "${id#\#}" new ;;
		"'change'") check_sink "${id#\#}" change ;;
	esac
done
