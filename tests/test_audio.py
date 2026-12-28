"""Replay PulseAudio sink events with synthetic Xperia playback counters."""

import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest


DEVICE = Path(__file__).resolve().parents[1] / "device/testing/device-sony-pdx213"
SOUND = runpy.run_path(str(DEVICE / "pdx213-sound.py"))
SINK = "alsa_output.platform-sound.HiFi__Speaker2__sink"


class ReceiverTests(unittest.TestCase):
    def replay(self, stall="", sink=SINK, change=False, recover=False):
        stub = """
pcm() {
    printf 'state: RUNNING\\nhw_ptr      : %s\\n' "$2" > "asound/card1/pcm${1}p/sub0/status"
}
sleep() {
    test "$1" = 0.4 || return 0
    frames=$((frames + 4800))
    test "$stall" = ear || pcm 0 "$frames"
    test "$stall" = bottom || pcm 2 "$frames"
    if test "$change" = yes; then touch changed; fi
}
pactl() {
    case "$1" in
        subscribe)
            touch playing
            echo "Event 'change' on sink #17"
            echo "Event 'change' on sink #17" ;;
        list)
            if test -f changed; then
                echo "18 bluez_output.headset driver RUNNING"
            elif test -f playing; then
                echo "17 $sink driver RUNNING"
            else
                echo "17 $sink driver SUSPENDED"
            fi ;;
        suspend-sink)
            echo "$2 $3"
            if test "$recover" = yes; then stall=; fi ;;
        *) exit 1 ;;
    esac
}
frames=0
pcm 0 0
pcm 2 0
"""
        script = (DEVICE / "pdx213-audio.sh").read_text().replace("/proc/asound", "asound")
        with tempfile.TemporaryDirectory() as work:
            root = Path(work) / "asound"
            for pcm in ("pcm0p", "pcm2p"):
                (root / "card1" / pcm / "sub0").mkdir(parents=True)
            (root / "cards").write_text(" 0 [USB ]: usb - USB\n 1 [III ]: sm8250 - Sony Xperia 10 III\n")
            return subprocess.run(
                ["sh", "-c", stub + script], cwd=work, text=True, capture_output=True,
                env={**os.environ, "stall": stall, "sink": sink,
                     "change": "yes" if change else "no", "recover": "yes" if recover else "no"},
                timeout=5, check=True,
            )

    def test_idle_resume_checks_each_leg_and_retries_only_once(self):
        for leg in ("ear", "bottom"):
            with self.subTest(leg=leg):
                result = self.replay(leg)
                self.assertEqual(result.stdout.splitlines(), ["17 1", "17 0"])
                self.assertIn("still stalled", result.stderr)

    def test_recovery_rechecks_both_counters(self):
        result = self.replay("ear", recover=True)
        self.assertEqual(result.stdout.splitlines(), ["17 1", "17 0"])
        self.assertIn("receiver playback stalled", result.stderr)
        self.assertNotIn("still stalled", result.stderr)

    def test_no_interruption_when_flowing_or_replaced(self):
        self.assertEqual(self.replay().stdout, "")
        self.assertEqual(self.replay("ear", change=True).stdout, "")

    def test_call_does_not_depend_on_loudspeaker(self):
        call = "alsa_output.platform-sound.Voice_Call__Earpiece__sink"
        self.assertEqual(self.replay("bottom", call).stdout, "")
        self.assertEqual(self.replay("ear", call).stdout.splitlines(), ["17 1", "17 0"])
        self.assertEqual(self.replay("ear", SINK.replace("Speaker2", "Speaker")).stdout, "")


class SelectorTests(unittest.TestCase):
    def test_current_mic_and_available_layouts(self):
        for mic in ("Mic1", "Mic2"):
            profiles = {f"HiFi ({mic}, Speaker{n})": {} for n in ("", "2", "3")}
            profiles[f"HiFi ({mic}, Speaker3)"]["available"] = "no"
            card = {"active_profile": f"HiFi ({mic}, Speaker2)", "profiles": profiles}
            modes = SOUND["speaker_profiles"](card, SINK)
            self.assertEqual(modes["Bottom speaker"], f"HiFi ({mic}, Speaker)")
            self.assertNotIn("Reversed stereo", modes)

    def test_stale_default_cannot_override_a_call_or_changed_route(self):
        profiles = {"HiFi (Mic1, Speaker)": {}, "HiFi (Mic1, Speaker2)": {}}
        for active in ("Voice Call (Mic1, Earpiece)", "HiFi (Mic1, Speaker)"):
            with self.assertRaises(RuntimeError):
                SOUND["speaker_profiles"]({"active_profile": active, "profiles": profiles}, SINK)
