"""Extract only fixed-mode register writes from the verified Lena v4a ODM."""

from pathlib import Path
import struct
import subprocess
from typing import NamedTuple


class Camera(NamedTuple):
    module: str
    address: int  # Sony's 8-bit I2C address, including any module override
    width: int
    height: int
    clock: int  # Chromatix mode clock in Hz
    init_rows: int
    mode_rows: int


CAMERAS = (
    Camera("imx486_wide", 0x34, 4032, 3016, 408_000_000, 60, 57),
    Camera("s5k4h7_front", 0x20, 3264, 2448, 362_000_000, 36, 50),
    Camera("s5k4h7_uwide", 0x5A, 3264, 2448, 362_000_000, 36, 50),
)
FILES = ("imx486_wide.bin", "s5k4h7_front.bin", "s5k4h7_ultrawide.bin")
SENSOR_IDS = {"imx486": (0x0016, 0x0486), "s5k4h7": (0x0019, 0x0900)}
SECTION = struct.Struct("<Q32s16xQQ")
SETTING = struct.Struct("<10Q")
RESOLUTION = struct.Struct("<10Qd25Q")


class Module:
    """Chromatix v2 stores references as IDs into a directory of named fields."""

    def __init__(self, data: bytes):
        if len(data) < 232 or not data.startswith(b"QTI Chromatix Header\0"):
            raise ValueError("Missing or invalid Chromatix module")
        length, version = struct.unpack_from("<II", data, 28)
        table, size = struct.unpack_from("<QQ", data, 168)
        base, payload_size = struct.unpack_from("<QQ", data, 192)
        if (version != 2 or length != len(data) or table != 232 or size % SECTION.size
                or table + size != base or base + payload_size + 32 != length):
            raise ValueError("Invalid v4a section directory")

        self.fields = {}
        for number, name, offset, size in SECTION.iter_unpack(data[table:base]):
            if number in self.fields or offset + size > payload_size or offset % 8 or size % 8:
                raise ValueError(f"Invalid Chromatix field {number}")
            label = name.rstrip(b"\0").decode("ascii")
            self.fields[number] = label, data[base + offset:base + offset + size]

    def field(self, number, name):
        if number not in self.fields or self.fields[number][0] != name:
            raise ValueError(f"Expected {name} at field {number}")
        return self.fields[number][1]

    def words(self, number, name):
        data = self.field(number, name)
        return struct.unpack(f"<{len(data) // 8}Q", data)

    def unique(self, name):
        matches = [value for label, value in self.fields.values() if label == name]
        if len(matches) != 1:
            raise ValueError(f"Expected one {name} field")
        return matches[0]

    def writes(self, number, count):
        """Only accept single-byte writes to the sensor with a 16-bit address."""
        data = self.field(number, "regSetting")
        if len(data) != count * SETTING.size:
            raise ValueError("Wrong register table length")
        for row in SETTING.iter_unpack(data):
            has_slave, slave, address, size, value_id, *flags, delay_id = row
            if has_slave or self.field(slave, "slaveAddr") or size != 1 or flags != [2, 1, 0, 1]:
                raise ValueError("Expected a sensor byte write")
            value, = self.words(value_id, "registerData")
            delay_us, = self.words(delay_id, "delayUs")
            delay_ms = (delay_us + 999) // 1000
            if address > 0xFFFF or value > 0xFF or delay_ms > 0xFF:
                raise ValueError("Register, value or delay out of range")
            if address == 0x0103 or (address == 0x0100 and value):
                raise ValueError("Unexpected reset or stream-on command")
            yield struct.pack(">HBB", address, value, delay_ms)

    def full_resolution(self, camera: Camera) -> bytes:
        driver = self.words(1, "sensorDriverData")
        if len(driver) != 95:
            raise ValueError("Unexpected sensor driver layout")
        name = self.field(driver[4], "sensorName").rstrip(b"\0").decode("ascii")
        override = self.unique("sensorSlaveAddress")
        address = struct.unpack("<Q", override)[0] if override else driver[5]
        if name != camera.module.split("_")[0] or driver[8:10] != SENSOR_IDS[name]:
            raise ValueError("Unexpected sensor name or chip ID")
        if address != camera.address:
            raise ValueError(f"Unexpected sensor address {address:#x}")
        if self.unique("laneAssign") != struct.pack("<Q", 0x3210):
            raise ValueError("Unsupported CSI lane order")
        power = self.field(driver[13], "powerSetting")
        clocks = [value for kind, value, _ in struct.iter_unpack("<3Q", power) if kind == 0]
        if clocks != [24_000_000]:
            raise ValueError("Expected a 24 MHz camera clock")

        # All three modules put the full-size 30 fps RAW10 stream first.
        _, _, count, modes_id = self.words(driver[41], "resolutionInfo")
        modes = self.field(modes_id, "resolutionData")
        if not count or len(modes) != count * RESOLUTION.size:
            raise ValueError("Invalid sensor mode list")
        mode = RESOLUTION.unpack_from(modes)
        stream = self.words(mode[2], "streamConfiguration")
        if mode[7] != camera.clock:
            raise ValueError(f"Unsupported mode clock {mode[7]} Hz")
        if (mode[1] != 1 or mode[10:12] != (30.0, 4)
                or len(stream) != 8 or stream[1] != 0x2B
                or stream[4:7] != (camera.width, camera.height, 10)):
            raise ValueError("Expected full resolution, 30 fps, four-lane RAW10")

        _, init_count, init_id = self.words(driver[70], "initSettings")
        mode_count, mode_id = mode[18:20]
        if (init_count, mode_count) != (camera.init_rows, camera.mode_rows):
            raise ValueError("Unexpected number of initialization or mode writes")
        init = b"".join(self.writes(init_id, init_count))
        return init + b"".join(self.writes(mode_id, mode_count))


def extract(odm: Path, work: Path) -> None:
    """Validate all modules before writing any firmware. debugfs can fail with status 0."""
    outputs = {}
    for camera, name in zip(CAMERAS, FILES):
        source = f"/lib64/camera/com.sony.sensormodule.{camera.module}.bin"
        data = subprocess.check_output(["debugfs", "-R", f"cat {source}", odm])
        try:
            outputs[name] = Module(data).full_resolution(camera)
        except (ValueError, struct.error) as error:
            raise ValueError(f"{source}: {error}") from error
    for name, contents in outputs.items():
        (work / name).write_bytes(contents)
