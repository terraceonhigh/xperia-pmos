#!/usr/bin/env python3
"""Compare boot headers without running installers or printing kernel command lines."""

import argparse
from pathlib import Path
import struct
import zipfile
import zlib


MAX_BOOT_SIZE = 96 * 1024 * 1024


def read_image(path: Path) -> bytes:
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            boots = [entry for entry in archive.infolist()
                     if Path(entry.filename).name == "hybris-boot.img"]
            if len(boots) != 1 or boots[0].file_size > MAX_BOOT_SIZE:
                raise ValueError("Expected one XQ-BT52 hybris-boot.img in the ZIP")
            return archive.read(boots[0])
    if path.stat().st_size > MAX_BOOT_SIZE:
        raise ValueError("Expected an Xperia boot image up to 96 MiB")
    return path.read_bytes()


def describe(data: bytes) -> list[str]:
    if len(data) < 1660 or data[:8] != b"ANDROID!":
        raise ValueError("Missing Android boot header")
    kernel, kaddr, initrd, raddr, second, saddr, tags, page, version, os = (
        struct.unpack_from("<10I", data, 8)
    )
    if version > 2 or page not in (2048, 4096, 8192, 16384):
        raise ValueError("Expected an Android v0, v1 or v2 image")
    start = page + (kernel + page - 1) // page * page
    if not kernel or start + initrd > len(data):
        raise ValueError("Truncated Android boot image")
    lines = [
        f"Header v{version}, page {page}, Android version field {os:#010x}",
        f"Kernel {kernel} bytes at {kaddr:#x}, ramdisk {initrd} bytes at {raddr:#x}",
        f"Second stage {second} bytes at {saddr:#x}, tags at {tags:#x}",
    ]
    if version == 2:
        size, address = struct.unpack_from("<IQ", data, 1648)
        lines.append(f"Separate DTB {size} bytes at {address:#x}")
    payload = data[page:page + kernel]
    if payload.startswith(b"\x1f\x8b"):
        reader = zlib.decompressobj(31)
        raw = reader.decompress(payload, 128 * 1024 * 1024)
        if not reader.eof:
            raise ValueError("Incomplete or oversized gzip stream")
        lines.append(f"gzip kernel {len(raw)} bytes, trailing data {len(reader.unused_data)} bytes")
    elif payload[56:60] == b"ARM\x64":
        lines.append("Uncompressed ARM64 kernel")
    else:
        lines.append("Unrecognized kernel encoding")
    lines.append("AVB footer present" if data[-64:-60] == b"AVBf" else "No AVB footer at file end")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", type=Path, nargs="+", help="boot.img files or an Xperia Sailfish ZIP")
    args = parser.parse_args()
    for path in args.images:
        try:
            print(path.name)
            for line in describe(read_image(path)):
                print(f"  {line}")
        except (ValueError, OSError, zipfile.BadZipFile, zlib.error) as error:
            parser.error(str(error))


if __name__ == "__main__":
    main()
