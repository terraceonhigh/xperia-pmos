#!/usr/bin/env python3
"""Check a Nura boot image against a single ext4 userdata image before flashing."""

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import re
import struct
import subprocess
import uuid
import zlib

from prepare import MODEM_PACKAGE, PACKAGE_NAMES, PACKAGES


PAGE = 4096
BOOT_LIMIT = 96 * 1024 * 1024
FDT_MAGIC = b"\xd0\x0d\xfe\xed"
COMMON_FILES = (
    "/usr/bin/pdx213-button",
    "/usr/lib/systemd/user/graphical-session.target.wants/pdx213-button-default.service",
    "/usr/libexec/pdx213-audio",
    "/usr/lib/systemd/user/graphical-session.target.wants/pdx213-audio.service",
    "/usr/share/applications/pdx213-button.desktop",
    "/usr/libexec/pdx213-sensors",
    "/usr/libexec/pdx213-sensor-setup",
    "/usr/lib/systemd/system/hexagonrpcd-adsp-sensorspd.service.d/30-pdx213.conf",
    "/usr/lib/systemd/system/iio-sensor-proxy.service.d/20-pdx213-sensors.conf",
    "/usr/share/mkinitfs/files/30-pdx213-gpu.files",
    "/usr/share/mkinitfs/hooks/10-pdx213-splash.sh",
    "/usr/share/mkinitfs/hooks-cleanup/30-pdx213-plymouth.sh",
    "/usr/lib/systemd/system/greetd.service.d/30-pdx213-greeter.conf",
    "/usr/share/feedbackd/themes/sony,pdx213.json",
    "/usr/lib/udev/rules.d/75-pdx213-fastrpc.rules",
    "/usr/share/alsa/ucm2/Sony/pdx213/HiFi.conf",
    "/usr/share/alsa/ucm2/Sony/pdx213/VoiceCall.conf",
    "/usr/share/alsa/ucm2/Sony/pdx213/Codec.conf",
    "/usr/share/alsa/ucm2/Sony/pdx213/Enhanced.conf",
    "/usr/share/plymouth/themes/pmos-spin/pmos-spin.script",
    "/usr/share/plymouth/themes/pmos-spin/top.png",
    "/usr/share/plymouth/themes/pmos-spin/left.png",
    "/usr/share/plymouth/themes/pmos-spin/right.png",
    "/usr/share/plymouth/themes/pmos-spin/error.png",
    "/usr/share/plymouth/themes/pdx213/pdx213.plymouth",
    "/usr/share/plymouth/themes/pdx213/pdx213.script",
    "/usr/bin/nfctool",
    "/usr/libexec/pdx213-firmware",
    "/usr/lib/firmware/qcom/sm6350/sony/pdx213/imx486_wide.bin",
    "/usr/lib/firmware/qcom/sm6350/sony/pdx213/s5k4h7_front.bin",
    "/usr/lib/firmware/qcom/sm6350/sony/pdx213/s5k4h7_ultrawide.bin",
    "/usr/lib/systemd/system/rmtfs.service.d/20-pdx213-rmtfs.conf",
    "/usr/bin/ta-service",
    "/usr/lib/systemd/system/ta-service-pdx213.service",
    "/usr/lib/systemd/system/multi-user.target.wants/ta-service-pdx213.service",
)
DEVELOPMENT_FILES = (
    "/usr/bin/pdx213-check",
    "/usr/share/mkinitfs/hooks-cleanup/20-pdx213-display.sh",
    "/usr/libexec/pdx213-usb-serial",
    "/usr/lib/systemd/system/usb-signaller-developer-mode.service.d/30-pdx213-console.conf",
    "/usr/lib/systemd/system/usb-signaller-tethering-mode.service.d/30-pdx213-console.conf",
    "/usr/lib/systemd/system/usb-signaller-mtp-mode.service.d/30-pdx213-console.conf",
    "/usr/lib/systemd/system/usb-signaller.service.d/30-pdx213-usb.conf",
    "/usr/lib/systemd/journald.conf.d/30-pdx213-journal.conf",
)


@dataclass(frozen=True)
class BootPayload:
    kernel: bytes
    tree: bytes
    ramdisk: bytes
    cmdline: str


def ext4_uuid(image: Path) -> uuid.UUID:
    with image.open("rb") as stream:
        stream.seek(1024)
        superblock = stream.read(1024)
    if superblock[56:58] != b"\x53\xef":
        raise ValueError("Expected raw ext4 at offset zero. Use --single-partition --no-sparse.")
    blocks = struct.unpack_from("<I", superblock, 4)[0]
    block_shift = struct.unpack_from("<I", superblock, 24)[0]
    if block_shift != 2 or not blocks or blocks * 4096 > image.stat().st_size:
        raise ValueError("Truncated filesystem or unexpected ext4 block size")
    return uuid.UUID(bytes=superblock[104:120])


def split_kernel(payload: bytes) -> tuple[bytes, bytes]:
    # Let gzip tell us where the compressed stream ends, then check the DTB.
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        image = decoder.decompress(payload, 128 * 1024 * 1024)
    except zlib.error as error:
        raise ValueError("Invalid compressed kernel") from error
    if not decoder.eof or image[56:60] != b"ARM\x64":
        raise ValueError("Expected a complete gzipped arm64 Image")
    dtb = decoder.unused_data
    if not dtb.startswith(FDT_MAGIC) or len(dtb) < 40:
        raise ValueError("Missing appended device tree")
    size = struct.unpack_from(">I", dtb, 4)[0]
    if size != len(dtb) or b"sony,pdx213\0" not in dtb:
        raise ValueError("Wrong or incomplete Xperia device tree")
    return payload[:-size], dtb


def parse_boot(data: bytes, root: uuid.UUID, *, lena: bool = False) -> BootPayload:
    if len(data) > BOOT_LIMIT:
        raise ValueError("Image exceeds the Xperia boot partition")
    if len(data) < PAGE or data[:8] != b"ANDROID!":
        raise ValueError("Invalid Android boot image")
    kernel_size, kernel_addr, ramdisk_size, ramdisk_addr = struct.unpack_from("<4I", data, 8)
    second_size, _, tags_addr, page_size, version = struct.unpack_from("<5I", data, 24)
    if version != 0 or page_size != PAGE or second_size:
        raise ValueError("Expected header v0, 4096-byte pages and no second stage")
    addresses = (0x8000, 0x2000000, 0x1e00000) if lena else (0x8000, 0x1000000, 0x100)
    if (kernel_addr, ramdisk_addr, tags_addr) != addresses:
        raise ValueError("Unexpected kernel, ramdisk or tags load address")
    kernel_end = PAGE + kernel_size
    ramdisk_start = (kernel_end + PAGE - 1) // PAGE * PAGE
    if not ramdisk_size or ramdisk_start + ramdisk_size > len(data):
        raise ValueError("Missing or incomplete initramfs")
    kernel, tree = split_kernel(data[PAGE:kernel_end])

    command = data[64:576].rstrip(b"\0") + data[608:1632].rstrip(b"\0")
    roots = []
    cmdline = command.decode("ascii")
    for option in cmdline.split():
        name, _, value = option.partition("=")
        if name in ("pmos.debug-shell", "pmos_debug_shell", "init", "rdinit", "rd.break"):
            raise ValueError(f"Unexpected boot override: {name}")
        if name in ("pmos.root_uuid", "pmos_root_uuid"):
            roots.append(uuid.UUID(value))
        if name in ("pmos.boot_uuid", "pmos_boot_uuid") and value and uuid.UUID(value) != root:
            raise ValueError("Boot image expects a separate boot filesystem")
    if roots != [root] or not root.int:
        raise ValueError("Boot command line and ext4 root UUID do not match")
    return BootPayload(kernel, tree, data[ramdisk_start:ramdisk_start + ramdisk_size], cmdline)


def check_boot(boot: Path, root: uuid.UUID, *, lena: bool = False) -> BootPayload:
    if boot.stat().st_size > BOOT_LIMIT:
        raise ValueError("Image exceeds the Xperia boot partition")
    return parse_boot(boot.read_bytes(), root, lena=lena)


def check_filesystem(userdata: Path) -> tuple[uuid.UUID, bytes]:
    root = ext4_uuid(userdata)
    subprocess.run(["e2fsck", "-fn", userdata], check=True)
    embedded = subprocess.check_output(["debugfs", "-R", "cat /boot/boot.img", userdata])
    return root, embedded


def check_pair(boot: Path, userdata: Path) -> uuid.UUID:
    root, embedded = check_filesystem(userdata)
    check_boot(boot, root)
    # A stale boot.img can share a UUID after rebuilding just the kernel.
    if embedded != boot.read_bytes():
        raise ValueError("Exported image differs from /boot/boot.img in userdata")
    return root


def installed(userdata: Path, path: str) -> bool:
    result = subprocess.run(
        ["debugfs", "-R", f"stat {path}", userdata],
        check=True, capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"},
    )
    if result.stdout.startswith("Inode:"):
        return True
    if "File not found" in result.stderr:
        return False
    raise ValueError(f"Unable to check {path}")


def check_development_files(userdata: Path, development: bool) -> None:
    profile = "development" if development else "release"
    for path in DEVELOPMENT_FILES:
        if installed(userdata, path) != development:
            raise ValueError(f"Incorrect {profile} image contents at {path}")


def check_profile(userdata: Path, profile: str) -> None:
    """Check installed files, including systemd drop-ins, in the exported image."""
    for path in COMMON_FILES:
        if not installed(userdata, path):
            raise ValueError(f"Incorrect {profile} image contents at {path}")
    check_development_files(userdata, profile == "development")


def port_versions() -> dict[str, str]:
    """Read the literal version fields without executing any packaging scripts."""
    versions = {}
    packages = [PACKAGES / name for name in PACKAGE_NAMES] + [MODEM_PACKAGE]
    for package in packages:
        recipe = (package / "APKBUILD").read_text()
        version = re.search(r"^pkgver=([\w.]+)$", recipe, re.MULTILINE)
        release = re.search(r"^pkgrel=(\d+)$", recipe, re.MULTILINE)
        if not version or not release:
            raise ValueError(f"Cannot read the package revision in {package}")
        versions[package.name] = f"{version[1]}-r{release[1]}"
    return versions


def check_versions(userdata: Path) -> None:
    """Catch a consistent but outdated install set before opening fastboot."""
    database = subprocess.check_output(
        ["debugfs", "-R", "cat /lib/apk/db/installed", userdata], text=True,
    )
    installed_versions = dict(re.findall(r"^P:([^\n]+)\nV:([^\n]+)$", database, re.MULTILINE))
    for package, expected in port_versions().items():
        actual = installed_versions.get(package, "missing")
        if actual != expected:
            raise ValueError(
                f"{package} is {actual}, expected {expected}. Build a fresh image from this checkout."
            )
    print("Verified current Xperia package revisions")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("boot", type=Path)
    parser.add_argument("userdata", type=Path)
    parser.add_argument("--profile", choices=("release", "development"))
    args = parser.parse_args()
    try:
        root = check_pair(args.boot, args.userdata)
        if args.profile:
            check_versions(args.userdata)
            check_profile(args.userdata, args.profile)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    print(f"Xperia boot header, kernel, DTB and root UUID verified ({root})")


if __name__ == "__main__":
    main()
