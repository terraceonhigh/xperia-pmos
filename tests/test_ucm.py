"""Exercise the real ALSA UCM parser with a virtual card and both amp states."""

import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest


PROFILE = Path(__file__).resolve().parents[1] / "device/testing/device-sony-pdx213"
UCM = Path(os.environ.get("ALSA_CONFIG_UCM2", "/usr/share/alsa/ucm2"))


@unittest.skipUnless(shutil.which("alsaucm"), "install alsa-utils for UCM tests")
@unittest.skipUnless((UCM / "codecs/wcd937x").is_dir(), "requires WCD937x UCM fragments")
class AudioProfileTests(unittest.TestCase):
    def parse(self, amplifier: bool) -> str:
        # The virtual card has no hardware ID or controls. Substitute only
        # these two inputs while leaving includes, routes and priorities intact.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for path in ("ucm.conf", "lib", "common", "codecs"):
                (root / path).symlink_to(UCM / path)
            (root / "conf.virt.d").mkdir()
            (root / "Sony/pdx213").mkdir(parents=True)
            shutil.copyfile(PROFILE / "pdx213.conf", root / "conf.virt.d/Pdx213.conf")
            for name in ("Amplifier.conf", "Earpiece.conf", "Enhanced.conf",
                         "Codec.conf", "HiFi.conf", "VoiceCall.conf"):
                data = (PROFILE / name).read_text().replace("${CardId}", "0")
                data = data.replace("Type ControlExists", "Type String")
                data = data.replace(
                    "Control \"name='aw882xx_pa_switch'\"",
                    f'String1 "True" String2 "{amplifier}"',
                )
                (root / "Sony/pdx213" / name).write_text(data)
            result = subprocess.run(
                ["alsaucm", "-c", "Pdx213", "dump", "text"],
                env={**os.environ, "ALSA_CONFIG_UCM2": directory},
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

    def test_base_profile(self):
        profile = self.parse(False)
        for device in ("Headphones", "Earpiece", "Mic1", "Mic2"):
            self.assertIn(f"Device.{device} ", profile)
        self.assertNotIn("Device.Speaker ", profile)

    def test_amplifier_profile(self):
        profile = self.parse(True)
        for name, channels, pcm in (
            ("Earpiece", 1, "hw:0,0"),
            ("Speaker", 1, "hw:0,2"),
            ("Speaker2", 2, "pdx213_stereo"),
            ("Speaker3", 2, "pdx213_reverse"),
            ("Speaker4", 2, "pdx213_mono"),
        ):
            device = profile.split(f"Device.{name} ", 1)[1].split("Device.", 1)[0]
            self.assertIn(f"PlaybackChannels {channels}", device)
            self.assertIn(pcm, device)

    def test_call_prefers_receiver_and_excludes_enhanced_sound(self):
        for amplifier in (False, True):
            voice = self.parse(amplifier).split('Verb."Voice Call" {', 1)[1]
            self.assertIn("Device.Mic1 ", voice)
            self.assertIn("Device.Earpiece ", voice)
            self.assertNotIn("Device.Speaker2 ", voice)
            self.assertNotIn("pdx213_stereo", voice)
            self.assertEqual("Device.Speaker " in voice, amplifier)
            if amplifier:
                speaker = voice.split("Device.Speaker ", 1)[1].split("Device.", 1)[0]
                ear = voice.split("Device.Earpiece ", 1)[1].split("Device.", 1)[0]
                self.assertIn("PlaybackPriority 50", speaker)
                self.assertIn("PlaybackPriority 100", ear)

    @unittest.skipUnless(shutil.which("aplay"), "install alsa-utils for routing tests")
    def test_channel_routes(self):
        # Replace the two physical endpoints. Exercise the real ALSA multi and
        # route plugins with silence, including their channel transformation.
        config = (PROFILE / "Enhanced.conf").read_text()
        config = config.replace("LibraryConfig.generic.Config.pcm", "pcm")
        config = config.replace("hw:${CardId},0,0", "null").replace("hw:${CardId},2,0", "null")
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "alsa.conf"
            path.write_text("pcm.null { type null }\n" + config)
            mix = "0*0.5 + 1*0.5"
            for mode, ear, bottom in (("stereo", "0", "1"), ("reverse", "1", "0"),
                                      ("mono", mix, mix)):
                playback = subprocess.run(
                    ["aplay", "-D", f"pdx213_{mode}", "-t", "raw", "-r", "48000",
                     "-f", "S16_LE", "-c", "2", "-v"],
                    env={**os.environ, "ALSA_CONFIG_PATH": str(path), "LC_ALL": "C"},
                    capture_output=True, input=bytes(19200), check=True, timeout=5,
                )
                self.assertIn(f"0 <- {ear}\n    1 <- {bottom}", playback.stderr.decode())


class SoundSelectorTests(unittest.TestCase):
    def test_preserve_mic_and_skip_missing_profiles(self):
        layouts = runpy.run_path(str(PROFILE / "pdx213-sound.py"))["layouts"]
        for mic in ("Mic1", "Mic2"):
            selected = f"HiFi ({mic}, Speaker)"
            reverse = f"HiFi ({mic}, Speaker3)"
            card = {"active_profile": selected, "profiles": {selected: {}, reverse: {}}}
            self.assertEqual([name for name, *_ in layouts(card)], [selected, reverse])
