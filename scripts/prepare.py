#!/usr/bin/env python3
"""Stage the Xperia packages in a Nura v26.12 checkout without mounting images."""

import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import zipfile

import camera_modes


REPO = Path(__file__).resolve().parents[1]
PACKAGES = REPO / "device/testing"
PACKAGE_NAMES = (
    "device-sony-pdx213",
    "firmware-sony-pdx213",
    "hexagonrpcd-sony-pdx213",
    "linux-sony-pdx213",
)
MODEM_PACKAGE = REPO / "modem/ta-service-pdx213"
IMAGE = "SW_binaries_for_Xperia_Android_13_4.19_v4a_lena.img"
ZIP_SHA256 = "870e5ce0e3e8ca1d254d53c3a579b070f37647021729121f7479d5f0951e4529"
FIRMWARE = "firmware-sony-pdx213-20261226"
FIRMWARE_FILES = (
    "a619_gmu.bin",
    "a615_zap.mdt",
    "a615_zap.b00",
    "a615_zap.b01",
    "a615_zap.b02",
    "lagoon_ipa_fws.mdt",
    "lagoon_ipa_fws.b00",
    "lagoon_ipa_fws.b01",
    "lagoon_ipa_fws.b02",
    "lagoon_ipa_fws.b03",
    "lagoon_ipa_fws.b04",
    "aw882xx_monitor.bin",
    "aw882xx_spk_reg.bin",
    "aw882xx_rcv_reg.bin",
)
FILES = FIRMWARE_FILES + camera_modes.FILES


def verify_zip(archive: Path) -> None:
    digest = hashlib.sha256()
    with archive.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != ZIP_SHA256:
        raise ValueError("Expected the original Sony Xperia 10 III Lena v4a ZIP")


def extract_firmware(archive: Path, work: Path) -> None:
    """Read only the required files from the verified sparse ODM image."""
    verify_zip(archive)
    with zipfile.ZipFile(archive) as source:
        source.extract(IMAGE, work)

    subprocess.run(["simg2img", IMAGE, "odm.raw"], cwd=work, check=True)
    camera_modes.extract(work / "odm.raw", work)
    for name in FIRMWARE_FILES:
        command = f"dump /firmware/{name} {name}"
        subprocess.run(["debugfs", "-R", command, "odm.raw"], cwd=work, check=True)
        # debugfs can exit successfully even if the requested file was missing.
        if not (work / name).is_file() or (work / name).stat().st_size == 0:
            raise ValueError(f"Sony image is missing /firmware/{name}")


def make_tar(work: Path) -> Path:
    """Use fixed metadata so abuild can verify the same digest on every host."""
    output = work / f"{FIRMWARE}.tar"
    with tarfile.open(output, "w", format=tarfile.USTAR_FORMAT) as archive:
        for name in FILES:
            source = work / name
            entry = tarfile.TarInfo(f"{FIRMWARE}/{name}")
            entry.size = source.stat().st_size
            with source.open("rb") as data:
                archive.addfile(entry, data)
    return output


def stage_packages(ports: Path, firmware: Path) -> None:
    destination = ports / "device/testing"
    recipe = PACKAGES / "firmware-sony-pdx213/APKBUILD"
    checksum = hashlib.sha512(firmware.read_bytes()).hexdigest()
    if f"{checksum}  {firmware.name}" not in recipe.read_text().splitlines():
        raise ValueError("Extracted firmware does not match the pinned APKBUILD")

    # Check all destinations before copying. Don't replace a local port.
    packages = [PACKAGES / name for name in PACKAGE_NAMES] + [MODEM_PACKAGE]
    for package in packages:
        target = ports / package.relative_to(REPO)
        if target.exists() or target.is_symlink():
            raise FileExistsError(f"{target} already exists. Use a fresh checkout.")

    for package in packages:
        shutil.copytree(package, ports / package.relative_to(REPO))
    shutil.copyfile(firmware, destination / "firmware-sony-pdx213" / firmware.name)


def select_amplifier(ports: Path) -> None:
    """Select the second kernel DTB only in a freshly staged checkout."""
    device = ports / "device/testing/device-sony-pdx213"
    info = device / "deviceinfo"
    recipe = device / "APKBUILD"
    old_hash = hashlib.sha512(info.read_bytes()).hexdigest()
    board = 'deviceinfo_dtb="qcom/sm6350-sony-xperia-lena-pdx213'
    if board + '"' not in info.read_text():
        raise ValueError("Unexpected device tree in deviceinfo")
    info.write_text(info.read_text().replace(board + '"', board + '-aw882xx"'))
    new_hash = hashlib.sha512(info.read_bytes()).hexdigest()
    recipe.write_text(recipe.read_text().replace(old_hash, new_hash))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Sony Lena v4a ZIP")
    parser.add_argument("ports", type=Path, help="fresh Nura v26.12 pmaports checkout")
    parser.add_argument("--aw882xx", action="store_true", help="only for boards with a confirmed AW882xx")
    args = parser.parse_args()

    try:
        config = (args.ports / "pmaports.cfg").read_text().splitlines()
        if "channel=v26.12" not in config:
            raise ValueError("Expected a Nura v26.12 checkout")
        with tempfile.TemporaryDirectory(prefix="pdx213-") as directory:
            work = Path(directory)
            extract_firmware(args.archive, work)
            stage_packages(args.ports, make_tar(work))
            if args.aw882xx:
                select_amplifier(args.ports)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        parser.error(str(error))

    print(f"Staged sony-pdx213 and verified Lena v4a in {args.ports}")


if __name__ == "__main__":
    main()
