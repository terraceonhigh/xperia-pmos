#!/usr/bin/env python3
"""Validate the XQ-BT52 install set. A write requires an explicit flash mode."""

import argparse
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from pack import PARTITIONS, USERDATA, check_install


def find_phone() -> str:
    output = subprocess.check_output(["fastboot", "devices"], text=True)
    devices = [line.split()[0] for line in output.splitlines() if line.endswith("fastboot")]
    if len(devices) != 1:
        raise ValueError("Connect exactly one fastboot device")
    return devices[0]


def getvar(serial: str, name: str) -> str:
    result = subprocess.run(
        ["fastboot", "-s", serial, "getvar", name],
        capture_output=True, text=True, timeout=15,
    )
    output = result.stdout + result.stderr
    match = re.search(rf"^{re.escape(name)}:\s*(\S+)", output, re.MULTILINE)
    if result.returncode or not match:
        raise ValueError(f"Unable to read fastboot variable {name}")
    return match.group(1)


def check_phone(serial: str, images: Path) -> str:
    if getvar(serial, "product") != "XQ-BT52" or getvar(serial, "unlocked") != "yes":
        raise ValueError("Expected an unlocked Sony Xperia 10 III XQ-BT52")
    if getvar(serial, "is-userspace") != "no":
        raise ValueError("Use bootloader fastboot mode, not Android fastbootd")
    if getvar(serial, "battery-soc-ok") != "yes":
        raise ValueError("Charge the phone before flashing")
    slot = getvar(serial, "current-slot")
    if slot not in ("a", "b"):
        raise ValueError("Unexpected active slot")
    targets = {f"{part}_{slot}": images / f"{part}.img" for part in PARTITIONS}
    targets["userdata"] = images / USERDATA
    for partition, image in targets.items():
        capacity = int(getvar(serial, f"partition-size:{partition}"), 0)
        if not 0 < image.stat().st_size <= capacity:
            raise ValueError(f"Invalid {image.name} size for {partition}")
    return slot


def flash(serial: str, partition: str, image: Path) -> None:
    print(f"Writing {partition}", flush=True)
    command = ["fastboot", "-s", serial, "-S", "256M", "flash", partition, str(image)]
    if subprocess.run(command, timeout=900).returncode:
        raise ValueError(f"Failed to write {partition}. Stay in fastboot and inspect the error.")


def check_written_slot(serial: str, slot: str) -> None:
    """Clear a stale unbootable flag only after writing the entire boot set."""
    if getvar(serial, "current-slot") != slot:
        raise ValueError("Active slot changed after flashing. Stay in fastboot.")
    flag = f"slot-unbootable:{slot}"
    if getvar(serial, flag) == "yes":
        print(f"Reactivating freshly written slot {slot}", flush=True)
        command = ["fastboot", "-s", serial, "set_active", slot]
        if subprocess.run(command, timeout=15).returncode:
            raise ValueError("Failed to reactivate the written slot. Stay in fastboot.")
    if getvar(serial, "current-slot") != slot or getvar(serial, flag) != "no":
        raise ValueError("Cannot confirm bootable slot. Stay in fastboot.")


def install(images: Path, *, erase_userdata: bool = False, boot_only: bool = False) -> None:
    if erase_userdata and boot_only:
        raise ValueError("Choose only one flash mode")
    root = check_install(images)
    serial = find_phone()
    slot = check_phone(serial, images)
    print(f"Verified XQ-BT52, slot {slot} and local filesystem UUID {root}", flush=True)
    if not erase_userdata and not boot_only:
        print("Dry run complete. No writes made.")
        return
    with tempfile.TemporaryDirectory(dir=images.parent) as temp:
        if erase_userdata:
            sparse = Path(temp) / "userdata.sparse"
            subprocess.run(["img2simg", images / USERDATA, sparse], check=True)
        else:
            print("Keeping userdata. Fastboot cannot verify the installed UUID.", flush=True)
        if check_phone(serial, images) != slot:
            raise ValueError("Active slot changed")
        if erase_userdata:
            flash(serial, "userdata", sparse)
        for part in PARTITIONS:
            flash(serial, f"{part}_{slot}", images / f"{part}.img")
    check_written_slot(serial, slot)
    print(f"Slot {slot} written. With only this phone connected, run fastboot reboot.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", type=Path, help="images directory produced by build.sh")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--erase-userdata", action="store_true",
                      help="replace userdata and the active slot's boot, dtbo and vbmeta")
    mode.add_argument("--boot-only", action="store_true",
                      help="write boot, dtbo and vbmeta only if this exact userdata is already installed")
    args = parser.parse_args()
    try:
        install(args.images, erase_userdata=args.erase_userdata, boot_only=args.boot_only)
    except (OSError, ValueError, struct.error, subprocess.SubprocessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
