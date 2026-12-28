#!/usr/bin/env python3
"""Turn a checked Nura export into an XQ-BT52 boot set. No phone access."""

import argparse
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

from check_images import (
    BootPayload, DEVELOPMENT_FILES, PAGE, check_boot, check_development_files,
    check_filesystem, check_pair, check_versions, installed, parse_boot,
)


USERDATA = "sony-pdx213.img"
PARTITIONS = ("boot", "dtbo", "vbmeta")
AMPLIFIER = b"awinic,aw882xx_smartpa\0"
AMP_DTB = "/boot/dtbs/qcom/sm6350-sony-xperia-lena-pdx213-aw882xx.dtb"


def android_tools(build: Path) -> dict[str, str]:
    """Use the host Android tools or the Python tools installed by pmbootstrap."""
    native = build.resolve() / "pmbootstrap/chroot_native/usr/bin"
    tools = {}
    for name in ("mkbootimg", "mkdtboimg", "avbtool"):
        path = shutil.which(name) or shutil.which(name, path=str(native))
        if not path:
            raise ValueError(f"Missing {name}. Run scripts/build.sh or install it on PATH.")
        tools[name] = str(Path(path).absolute())
    return tools


def lena_cmdline(source: str, *, development: bool = False) -> str:
    fields = source.split()
    if "androidboot.hardware=qcom" not in fields:
        raise ValueError("Unexpected Nura hardware argument")
    fields[fields.index("androidboot.hardware=qcom")] = "androidboot.hardware=pdx213"
    fields += ["androidboot.bootdevice=1d84000.ufshc", "androidboot.fstab_suffix=pdx213"]
    # Development adds a USB login in userspace. Keep Nura's Plymouth startup.
    if "quiet" not in fields or "splash" not in fields:
        raise ValueError("Missing Nura quiet splash arguments")
    if development:
        fields.append("plymouth.debug=stream:/run/pdx213-plymouth.log")
    return " ".join(fields)


def check_rmtfs(tree: Path) -> None:
    """Keep the modem's 0xfe901000 + 0x280000 window between two guard pages."""
    node = "/reserved-memory/rmtfs@fe900000"
    values = subprocess.check_output([
        "fdtget", "-tx", "-d", "missing", tree,
        node, "reg", node, "qcom,client-id", node, "qcom,vmid",
        node, "no-map", node, "qcom,use-guard-pages",
    ], text=True).splitlines()
    # Boolean properties are empty when present. VMID 0xf is MSS_MSA.
    if values != ["0 fe900000 0 282000", "1", "f", "", ""]:
        raise ValueError("Unexpected Xperia RMTFS memory reservation or guard pages")


def prepare_tree(folder: Path, tree: bytes, *, development: bool = False) -> None:
    """Supply the label and external fixup required by Qualcomm's libufdt."""
    (folder / "base.dtb").write_bytes(tree)
    source = Path(__file__).with_name("pdx213-board.dtso").resolve()
    # The base matches Lena. The overlay supplies the phone's precise board ID.
    subprocess.run(["fdtput", "-t", "x", "base.dtb", "/", "qcom,board-id", "0", "0"],
                   cwd=folder, check=True)
    subprocess.run(["fdtput", "-t", "x", "base.dtb", "/", "phandle", "1000"],
                   cwd=folder, check=True)
    subprocess.run(["fdtput", "-p", "-t", "s", "base.dtb", "/__symbols__", "pdx213_root", "/"],
                   cwd=folder, check=True)
    if development:
        # Include Linux emergency restarts and shutdowns in the existing ramoops area.
        subprocess.run(["fdtput", "-t", "u", "base.dtb", "/reserved-memory/ramoops@ffc00000",
                        "max-reason", "4"], cwd=folder, check=True)
    # Reject phandle collisions, missing fixups and overlays that fail to merge.
    subprocess.run(["dtc", "-q", "-I", "dtb", "-O", "null", "base.dtb"], cwd=folder, check=True)
    subprocess.run(["dtc", "-@", "-I", "dts", "-O", "dtb", "-o", "board.dtbo", source],
                   cwd=folder, check=True)
    fixup = subprocess.check_output(
        ["fdtget", "board.dtbo", "/__fixups__", "pdx213_root"], cwd=folder, text=True,
    )
    if fixup.strip() != "/fragment@0:target:0":
        raise ValueError("Missing Qualcomm overlay fixup for the root node")
    subprocess.run(["fdtoverlay", "-i", "base.dtb", "-o", "combined.dtb", "board.dtbo"],
                   cwd=folder, check=True)
    board = subprocess.check_output(
        ["fdtget", "-tx", "combined.dtb", "/", "qcom,board-id"], cwd=folder, text=True,
    )
    if board.strip() != "1000b 0":
        raise ValueError("Overlay did not select the Xperia 10 III")
    check_rmtfs(folder / "combined.dtb")


def pack_images(folder: Path, tools: dict[str, str], payload: BootPayload, userdata: Path,
                *, development: bool, aw882xx: bool) -> None:
    check_development_files(userdata, development)
    tree = payload.tree
    if aw882xx and AMPLIFIER not in tree:
        tree = subprocess.check_output(["debugfs", "-R", f"cat {AMP_DTB}", userdata])
        if AMPLIFIER not in tree:
            raise ValueError("Missing AW882xx tree in userdata")
    prepare_tree(folder, tree, development=development)
    (folder / "Image.gz-dtb").write_bytes(payload.kernel + (folder / "base.dtb").read_bytes())
    (folder / "initramfs").write_bytes(payload.ramdisk)
    subprocess.run([
        tools["mkbootimg"], "--header_version", "0", "--pagesize", str(PAGE),
        "--kernel", "Image.gz-dtb", "--ramdisk", "initramfs", "--base", "0",
        "--kernel_offset", "0x8000", "--ramdisk_offset", "0x02000000",
        "--tags_offset", "0x01e00000",
        "--cmdline", lena_cmdline(payload.cmdline, development=development),
        "-o", "boot.img",
    ], cwd=folder, check=True)
    subprocess.run([tools["mkdtboimg"], "create", "dtbo.img", "--page_size=2048", "board.dtbo"],
                   cwd=folder, check=True)
    # Sony's DT table ends at total_size rather than at the next page.
    table = (folder / "dtbo.img").read_bytes()
    size = struct.unpack_from(">I", table, 4)[0]
    if table[64:size] != (folder / "board.dtbo").read_bytes() or any(table[size:]):
        raise ValueError("Unexpected Android DT table contents")
    (folder / "dtbo.img").write_bytes(table[:size])


def verify_manifest(folder: Path, avbtool: str, key: Path | None = None) -> None:
    """Verify signatures and require full hash coverage of both boot partitions."""
    info = subprocess.check_output([avbtool, "info_image", "--image", "vbmeta.img"],
                                   cwd=folder, text=True)
    fields = re.findall(r"^\s*Partition Name:\s*(\S+)", info, re.MULTILINE)
    sizes = re.findall(r"^\s*Image Size:\s*(\d+) bytes", info, re.MULTILINE)
    flags = re.findall(r"^\s*Flags:\s*(\S+)", info, re.MULTILINE)
    expected = [str((folder / f"{name}.img").stat().st_size) for name in ("boot", "dtbo")]
    if (fields != ["boot", "dtbo"] or sizes != expected or flags != ["0", "0", "0"]
            or info.count("Hash descriptor:") != 2
            or not re.search(r"^Algorithm:\s*SHA256_RSA4096$", info, re.MULTILINE)):
        raise ValueError("Expected signed AVB hashes covering all of boot.img and dtbo.img")
    args = [avbtool, "verify_image", "--image", "vbmeta.img"]
    if key:
        args += ["--key", key]
    subprocess.run(args, cwd=folder, check=True)


def sign_images(folder: Path, avbtool: str, key: Path) -> None:
    descriptors = []
    for name, size in (("boot", 96), ("dtbo", 24)):
        descriptor = f"{name}.descriptor"
        subprocess.run([
            avbtool, "add_hash_footer", "--image", f"{name}.img",
            "--partition_name", name, "--partition_size", str(size * 1024 * 1024),
            "--hash_algorithm", "sha256", "--do_not_append_vbmeta_image",
            "--output_vbmeta_image", descriptor,
        ], cwd=folder, check=True)
        descriptors += ["--include_descriptors_from_image", descriptor]
    subprocess.run([
        avbtool, "make_vbmeta_image", "--output", "vbmeta.img", *descriptors,
        "--algorithm", "SHA256_RSA4096", "--key", key, "--padding_size", "4096",
    ], cwd=folder, check=True)
    verify_manifest(folder, avbtool, key)


def sign_once(folder: Path, avbtool: str) -> None:
    """Keep the per-build key in memory while avbtool signs and verifies."""
    with os.fdopen(os.memfd_create("pdx213"), "wb") as stream:
        subprocess.run([
            "openssl", "genpkey", "-quiet", "-algorithm", "RSA",
            "-pkeyopt", "rsa_keygen_bits:4096",
        ], stdout=stream, check=True)
        sign_images(folder, avbtool, Path(f"/proc/{os.getpid()}/fd/{stream.fileno()}"))


def check_install(folder: Path) -> str:
    """Rebuild from the embedded export to catch mixed kernels even with a shared UUID."""
    tools = android_tools(folder.parent)
    userdata = folder / USERDATA
    root, embedded = check_filesystem(userdata)
    original = parse_boot(embedded, root)
    packed = check_boot(folder / "boot.img", root, lena=True)
    verify_manifest(folder, tools["avbtool"])
    development = installed(userdata, DEVELOPMENT_FILES[0])
    with tempfile.TemporaryDirectory() as work:
        expected = Path(work)
        pack_images(expected, tools, original, userdata, development=development,
                    aw882xx=AMPLIFIER in packed.tree)
        for name in ("boot.img", "dtbo.img"):
            if (expected / name).read_bytes() != (folder / name).read_bytes():
                raise ValueError(f"{name} does not match the Nura filesystem and Lena layout")
    check_versions(userdata)
    return str(root)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path, help="directory with the original pmbootstrap pair")
    parser.add_argument("output", type=Path, help="separate install image directory")
    parser.add_argument("--development", action="store_true", help="require the USB console package")
    parser.add_argument("--aw882xx", action="store_true", help="select the packaged 0x34 amplifier tree")
    parser.add_argument("--key", type=Path, help="external RSA-4096 signing key instead of a one-time key")
    args = parser.parse_args()
    boot = args.export / "boot.img"
    userdata = args.export / USERDATA
    try:
        tools = android_tools(args.export.parent)
        root = check_pair(boot, userdata)
        original = check_boot(boot, root)
        output = args.output
        if output.resolve() == args.export.resolve() or output.is_symlink():
            raise ValueError("The install images need their own output directory")
        if output.exists() and (not (output / USERDATA).is_symlink()
                                or (output / USERDATA).resolve() != userdata.resolve()):
            raise ValueError("Use a new output directory separate from the pmbootstrap export")
        with tempfile.TemporaryDirectory(dir=output.parent) as work:
            folder = Path(work)
            pack_images(folder, tools, original, userdata, development=args.development,
                        aw882xx=args.aw882xx)
            check_boot(folder / "boot.img", root, lena=True)
            if args.key:
                sign_images(folder, tools["avbtool"], args.key.resolve(strict=True))
            else:
                sign_once(folder, tools["avbtool"])
            output.mkdir(exist_ok=True)
            if not (output / USERDATA).is_symlink():
                (output / USERDATA).symlink_to(os.path.relpath(userdata, output))
            for part in PARTITIONS:
                (folder / f"{part}.img").replace(output / f"{part}.img")
    except (OSError, ValueError, struct.error, subprocess.SubprocessError) as error:
        parser.error(str(error))
    print(f"Verified Lena boot set in {output} for root UUID {root}")


if __name__ == "__main__":
    main()
