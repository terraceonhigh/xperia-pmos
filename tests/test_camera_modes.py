"""Synthetic Chromatix records only. No Sony files, hardware or debugfs required."""

from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import camera_modes


def module(camera, *, mclk=24_000_000, depth=10, register=0x4567, value=42,
           size=1, delay=1501, data_type=1, lanes=0x3210, override=None):
    """Build a directory with separate init, mode and unrelated tables."""
    fields = [("sensorDriverData", b"")]

    def add(name, data):
        fields.append((name, data))
        return len(fields)

    def words(name, *values):
        return add(name, struct.pack(f"<{len(values)}Q", *values))

    def table(address, count):
        row = struct.pack("<10Q", 0, words("slaveAddr"), address, size,
                          words("registerData", value), 2, data_type, 0, 1,
                          words("delayUs", delay))
        return add("regSetting", row * count)

    driver = [0] * 95
    sensor = camera.module.split("_")[0]
    driver[4] = add("sensorName", sensor.encode().ljust(8, b"\0"))
    driver[5] = 0x34 if sensor == "imx486" else 0x20
    driver[8:10] = camera_modes.SENSOR_IDS[sensor]
    if override is None:
        override = [camera.address] if camera.address != driver[5] else []
    words("sensorSlaveAddress", *override)
    words("laneAssign", lanes)
    driver[13] = words("powerSetting", 0, mclk, 1)

    # Keep directory order different from write order. Only references count.
    table(0x0100, 1)
    stream = words("streamConfiguration", 0, 43, 0, 0, camera.width, camera.height, depth, 1)
    mode = [0] * 36
    mode[1:3] = 1, stream
    mode[7] = camera.clock
    mode[10:12] = 30.0, 4
    mode[18:20] = camera.mode_rows, table(register, camera.mode_rows)
    modes = add("resolutionData", struct.pack("<10Qd25Q", *mode))
    driver[41] = words("resolutionInfo", 0, 0, 1, modes)
    init = table(0x1234, camera.init_rows)
    driver[70] = words("initSettings", 0, camera.init_rows, init)
    fields[0] = "sensorDriverData", struct.pack("<95Q", *driver)

    directory = bytearray()
    payload = bytearray()
    for number, (name, data) in enumerate(fields, 1):
        directory.extend(struct.pack("<Q32s16xQQ", number, name.encode(), len(payload), len(data)))
        payload.extend(data)
    header = bytearray(b"QTI Chromatix Header".ljust(232, b"\0"))
    base = len(header) + len(directory)
    struct.pack_into("<II", header, 28, base + len(payload) + 32, 2)
    struct.pack_into("<QQ", header, 168, len(header), len(directory))
    struct.pack_into("<QQ", header, 192, base, len(payload))
    return header + directory + payload + bytes(32)


class CameraModeTests(unittest.TestCase):
    def test_extracts_only_ordered_writes_with_millisecond_delays(self):
        modules = [module(camera) for camera in camera_modes.CAMERAS]
        with tempfile.TemporaryDirectory() as work:
            with patch("subprocess.check_output", side_effect=modules):
                camera_modes.extract(Path("odm.raw"), Path(work))
            for name, camera in zip(camera_modes.FILES, camera_modes.CAMERAS):
                result = (Path(work) / name).read_bytes()
                self.assertEqual(result, b"\x12\x34\x2a\x02" * camera.init_rows
                                 + b"\x45\x67\x2a\x02" * camera.mode_rows)

    def test_missing_last_module_leaves_no_firmware(self):
        modules = [module(camera) for camera in camera_modes.CAMERAS[:2]] + [b""]
        with tempfile.TemporaryDirectory() as work:
            with patch("subprocess.check_output", side_effect=modules):
                with self.assertRaisesRegex(ValueError, "s5k4h7_uwide"):
                    camera_modes.extract(Path("odm.raw"), Path(work))
            self.assertEqual(list(Path(work).iterdir()), [])

    def test_ultrawide_needs_its_own_address_and_keeps_standby(self):
        camera = camera_modes.CAMERAS[2]
        with self.assertRaisesRegex(ValueError, "address"):
            camera_modes.Module(module(camera, override=[])).full_resolution(camera)
        data = module(camera, register=0x0100, value=0, delay=0)
        result = camera_modes.Module(data).full_resolution(camera)
        self.assertEqual(result[-4:], b"\x01\x00\x00\x00")

    def test_rejects_unsupported_modes_and_unsafe_writes(self):
        camera = camera_modes.CAMERAS[0]
        for change in (dict(mclk=19_200_000), dict(depth=12), dict(lanes=0x0123),
                       dict(override=[0x5A]), dict(size=2), dict(data_type=2),
                       dict(value=256), dict(delay=255001), dict(register=0x10000),
                       dict(register=0x0100, value=1), dict(register=0x0103)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                camera_modes.Module(module(camera, **change)).full_resolution(camera)
        with self.assertRaisesRegex(ValueError, "mode clock"):
            camera_modes.Module(module(camera._replace(clock=1))).full_resolution(camera)

    def test_rejects_truncation_and_invalid_references(self):
        data = module(camera_modes.CAMERAS[0])
        with self.assertRaises(ValueError):
            camera_modes.Module(data[:-1])
        struct.pack_into("<Q", data, 232 + 56, len(data))
        with self.assertRaisesRegex(ValueError, "field 1"):
            camera_modes.Module(data)
