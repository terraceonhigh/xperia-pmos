"""Offline tests. No phone, network or Sony files required."""

import gzip
import hashlib
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import check_images
import flash
import pack
import prepare


class TemporaryFiles(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)


class ImageTests(TemporaryFiles):
    def setUp(self):
        super().setUp()
        self.root_id = uuid.uuid4()
        self.root = self.work / "sony-pdx213.img"
        filesystem = bytearray(4096)
        struct.pack_into("<I", filesystem, 1024 + 4, 1)
        struct.pack_into("<I", filesystem, 1024 + 24, 2)
        filesystem[1080:1082] = b"\x53\xef"
        filesystem[1128:1144] = self.root_id.bytes
        self.root.write_bytes(filesystem)

        self.boot = self.work / "boot.img"
        self.header = bytearray(4096)
        self.header[:8] = b"ANDROID!"
        command = f"pmos.root_uuid={self.root_id}".encode()
        self.header[64:576] = b" " * 512
        self.header[608:608 + len(command)] = command
        tree = check_images.FDT_MAGIC + struct.pack(">I", 52) + bytes(32) + b"sony,pdx213\0"
        self.kernel = gzip.compress(bytes(56) + b"ARM\x64") + tree
        struct.pack_into("<8I", self.header, 8, len(self.kernel), 0x8000, 4,
                         0x1000000, 0, 0, 0x100, 4096)
        self.write_boot()

    def write_boot(self):
        self.boot.write_bytes(self.header + self.kernel.ljust(4096, b"\0") + b"init")

    def test_extended_command_line(self):
        root = check_images.ext4_uuid(self.root)
        self.assertEqual(root, self.root_id)
        check_images.check_boot(self.boot, root)

    def test_unrelated_root(self):
        with self.assertRaisesRegex(ValueError, "UUID"):
            check_images.check_boot(self.boot, uuid.uuid4())

    def test_debug_boot_overrides(self):
        for option in (b"pmos.debug-shell", b"pmos_debug_shell=1", b"init=/bin/sh",
                       b"rdinit=/bin/sh", b"rd.break"):
            with self.subTest(option=option):
                self.header[64:576] = option.ljust(512)
                self.write_boot()
                with self.assertRaisesRegex(ValueError, "override"):
                    check_images.check_boot(self.boot, self.root_id)

    def test_profile_requires_every_development_file_to_match(self):
        present = set(check_images.COMMON_FILES)

        def stat(command, **kwargs):
            path = command[2].removeprefix("stat ")
            if path in present:
                return subprocess.CompletedProcess(command, 0, "Inode: 19", "")
            return subprocess.CompletedProcess(command, 0, "", "File not found")

        with patch("subprocess.run", side_effect=stat):
            check_images.check_profile(self.root, "release")
            for path in check_images.DEVELOPMENT_FILES:
                with self.subTest(path=path):
                    present.add(path)
                    with self.assertRaisesRegex(ValueError, "release"):
                        check_images.check_profile(self.root, "release")
                    present.remove(path)
            present.update(check_images.DEVELOPMENT_FILES)
            check_images.check_profile(self.root, "development")
            for path in list(present):
                with self.subTest(path=path):
                    present.remove(path)
                    with self.assertRaisesRegex(ValueError, "development"):
                        check_images.check_profile(self.root, "development")
                    present.add(path)

    def test_stale_kernel_with_matching_uuid(self):
        with patch("subprocess.run"), patch("subprocess.check_output", return_value=b"old"):
            with self.assertRaisesRegex(ValueError, "differs"):
                check_images.check_pair(self.boot, self.root)

    def test_require_current_port_packages_even_if_image_pair_matches(self):
        packages = check_images.port_versions()
        self.assertIn("linux-sony-pdx213", packages)
        self.assertIn("device-sony-pdx213", packages)
        current = "".join(f"P:{name}\nV:{version}\n\n" for name, version in packages.items())
        with patch("subprocess.check_output", return_value=current) as read:
            check_images.check_versions(self.root)
            for name, version in packages.items():
                with self.subTest(package=name):
                    read.return_value = current.replace(f"P:{name}\nV:{version}", f"P:{name}\nV:old")
                    with self.assertRaisesRegex(ValueError, name):
                        check_images.check_versions(self.root)
            read.return_value = ""
            with self.assertRaisesRegex(ValueError, "missing"):
                check_images.check_versions(self.root)

    def test_wrong_board(self):
        self.kernel = self.kernel.replace(b"pdx213", b"pdx215")
        self.write_boot()
        with self.assertRaisesRegex(ValueError, "device tree"):
            check_images.check_boot(self.boot, self.root_id)

    def test_rmtfs_requires_guarded_modem_window(self):
        properties = ["0 fe900000 0 282000", "1", "f", "", ""]
        with patch("subprocess.check_output") as read:
            read.return_value = "\n".join(properties) + "\n"
            pack.check_rmtfs(self.work / "combined.dtb")
            for index, wrong in enumerate(["0 fe901000 0 280000", "0", "0", "missing", "missing"]):
                with self.subTest(index=index):
                    changed = properties.copy()
                    changed[index] = wrong
                    read.return_value = "\n".join(changed) + "\n"
                    with self.assertRaisesRegex(ValueError, "RMTFS"):
                        pack.check_rmtfs(self.work / "combined.dtb")

    @unittest.skipUnless(shutil.which("dtc"), "device-tree-compiler required")
    def test_only_development_records_linux_shutdowns(self):
        source = b"""
        /dts-v1/;
        / {
            reserved-memory {
                ramoops@ffc00000 { compatible = "ramoops"; };
                rmtfs@fe900000 {
                    reg = <0 0xfe900000 0 0x282000>;
                    no-map;
                    qcom,client-id = <1>;
                    qcom,vmid = <15>;
                    qcom,use-guard-pages;
                };
            };
        };
        """
        tree = subprocess.check_output(["dtc", "-q", "-I", "dts", "-O", "dtb"], input=source)
        for development in (True, False):
            with self.subTest(development=development):
                pack.prepare_tree(self.work, tree, development=development)
                reason = subprocess.check_output([
                    "fdtget", "-tu", "-d", "absent", self.work / "combined.dtb",
                    "/reserved-memory/ramoops@ffc00000", "max-reason",
                ], text=True).strip()
                self.assertEqual(reason, "4" if development else "absent")

    def test_truncated_images(self):
        self.root.write_bytes(self.root.read_bytes()[:2048])
        with self.assertRaises(ValueError):
            check_images.ext4_uuid(self.root)
        self.boot.write_bytes(self.boot.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            check_images.check_boot(self.boot, self.root_id)

    def test_lena_addresses_and_nura_splash(self):
        source = "quiet splash androidboot.hardware=qcom pmos.root_uuid=" + str(self.root_id)
        command = pack.lena_cmdline(source)
        self.assertIn("androidboot.hardware=pdx213", command)
        self.assertIn("androidboot.bootdevice=1d84000.ufshc", command)
        self.assertNotIn("panic=", command)
        self.assertNotIn("loglevel=", command)
        self.assertIn("quiet", command.split())
        self.assertIn("splash", command.split())
        self.assertNotIn("plymouth.debug", command)
        development = pack.lena_cmdline(source, development=True)
        self.assertIn("plymouth.debug=stream:/run/pdx213-plymouth.log", development.split())
        self.assertIn(str(self.root_id), command)
        for flag in ("quiet", "splash"):
            with self.assertRaisesRegex(ValueError, "splash"):
                pack.lena_cmdline(source.replace(flag, ""))
        with self.assertRaisesRegex(ValueError, "address"):
            check_images.check_boot(self.boot, self.root_id, lena=True)
        struct.pack_into("<I", self.header, 20, 0x02000000)
        struct.pack_into("<I", self.header, 32, 0x01e00000)
        self.write_boot()
        check_images.check_boot(self.boot, self.root_id, lena=True)
        with self.assertRaisesRegex(ValueError, "address"):
            check_images.check_boot(self.boot, self.root_id)

    def test_avb_requires_both_hashes_and_full_lengths(self):
        (self.work / "dtbo.img").write_bytes(b"overlay")
        manifest = f"""Algorithm: SHA256_RSA4096
Flags: 0
    Hash descriptor:
      Image Size: {self.boot.stat().st_size} bytes
      Partition Name: boot
      Flags: 0
    Hash descriptor:
      Image Size: 7 bytes
      Partition Name: dtbo
      Flags: 0
"""
        with patch("subprocess.check_output", return_value=manifest), patch("subprocess.run") as verify:
            pack.verify_manifest(self.work, "avbtool")
            verify.assert_called_once_with(["avbtool", "verify_image", "--image", "vbmeta.img"],
                                           cwd=self.work, check=True)
        for field, wrong in (("Flags: 0", "Flags: 1"), ("dtbo", "vendor"),
                             ("7 bytes", "2 bytes"), ("SHA256_RSA4096", "NONE")):
            with self.subTest(field=field), patch("subprocess.check_output",
                                                  return_value=manifest.replace(field, wrong)):
                with self.assertRaisesRegex(ValueError, "signed AVB"):
                    pack.verify_manifest(self.work, "avbtool")

    def test_flash_guards(self):
        (self.work / "dtbo.img").write_bytes(b"dtbo")
        (self.work / "vbmeta.img").write_bytes(b"metadata")
        values = {
            "product": "XQ-BT52", "unlocked": "yes", "current-slot": "b",
            "is-userspace": "no", "battery-soc-ok": "yes",
            "partition-size:boot_b": "0x6000000", "partition-size:userdata": "0x100000",
            "partition-size:dtbo_b": "0x1800000", "partition-size:vbmeta_b": "0x10000",
        }
        with patch.object(flash, "getvar", side_effect=lambda device, key: values[key]):
            self.assertEqual(flash.check_phone("test", self.work), "b")
            for key, bad in (
                ("current-slot", "c"),
                ("unlocked", "no"),
                ("product", "other"),
                ("partition-size:userdata", "4"),
                ("partition-size:boot_b", "4"),
                ("partition-size:dtbo_b", "2"),
                ("partition-size:vbmeta_b", "4"),
                ("is-userspace", "yes"),
                ("battery-soc-ok", "no"),
            ):
                with self.subTest(key=key), patch.dict(values, {key: bad}):
                    with self.assertRaises(ValueError):
                        flash.check_phone("test", self.work)

    def test_signed_set_with_unrelated_ramdisk(self):
        embedded = self.boot.read_bytes()
        struct.pack_into("<I", self.header, 20, 0x02000000)
        struct.pack_into("<I", self.header, 32, 0x01e00000)
        self.write_boot()
        correct = self.boot.read_bytes()
        self.boot.write_bytes(correct[:-4] + b"oops")

        def pack_expected(folder, *args, **kwargs):
            (folder / "boot.img").write_bytes(correct)

        with patch.object(pack, "android_tools", return_value={"avbtool": "avbtool"}), \
                patch.object(pack, "check_filesystem", return_value=(self.root_id, embedded)), \
                patch.object(pack, "installed", return_value=False), \
                patch.object(pack, "verify_manifest") as verified, \
                patch.object(pack, "pack_images", side_effect=pack_expected):
            with self.assertRaisesRegex(ValueError, "boot.img does not match"):
                pack.check_install(self.work)
            verified.assert_called_once()

    @patch("subprocess.run")
    @patch.object(flash, "getvar")
    def test_verify_written_slot(self, getvar, run):
        run.return_value.returncode = 0
        getvar.side_effect = ["a", "no", "a", "no"]
        flash.check_written_slot("test", "a")
        run.assert_not_called()
        getvar.side_effect = ["b", "yes", "b", "no"]
        flash.check_written_slot("test", "b")
        run.assert_called_once_with(["fastboot", "-s", "test", "set_active", "b"], timeout=15)
        run.reset_mock()
        getvar.side_effect = ["b"]
        with self.assertRaisesRegex(ValueError, "slot changed"):
            flash.check_written_slot("test", "a")
        run.assert_not_called()
        getvar.side_effect = ["a", "yes", "a", "yes"]
        with self.assertRaisesRegex(ValueError, "bootable slot"):
            flash.check_written_slot("test", "a")

    @patch.object(flash, "check_written_slot")
    @patch("builtins.print")
    @patch.object(flash, "find_phone", return_value="test")
    @patch.object(flash, "check_install", return_value="test-uuid")
    @patch.object(flash, "check_phone", return_value="a")
    @patch.object(flash, "flash")
    @patch("subprocess.run")
    def test_flash_modes(self, run, write, phone, check, find, _print, verify):
        flash.install(self.work)
        check.assert_called_once_with(self.work)
        find.assert_called_once()
        write.assert_not_called()
        verify.assert_not_called()
        run.assert_not_called()
        expected = ["boot_a", "dtbo_a", "vbmeta_a"]
        flash.install(self.work, boot_only=True)
        verify.assert_called_once_with("test", "a")
        self.assertEqual([call.args[1] for call in write.call_args_list], expected)
        run.assert_not_called()
        write.reset_mock()
        flash.install(self.work, erase_userdata=True)
        self.assertEqual([call.args[1] for call in write.call_args_list], ["userdata", *expected])
        self.assertEqual(run.call_args.args[0][0], "img2simg")
        verify.reset_mock()
        write.side_effect = ValueError("write failed")
        with self.assertRaisesRegex(ValueError, "write failed"):
            flash.install(self.work, boot_only=True)
        verify.assert_not_called()
        write.side_effect = None
        write.reset_mock()
        phone.side_effect = ["a", "b"]
        with self.assertRaisesRegex(ValueError, "slot changed"):
            flash.install(self.work, boot_only=True)
        write.assert_not_called()
        find.reset_mock()
        check.side_effect = ValueError("Invalid image set")
        with self.assertRaisesRegex(ValueError, "Invalid image set"):
            flash.install(self.work, erase_userdata=True)
        find.assert_not_called()
        write.assert_not_called()


class FirmwareTests(TemporaryFiles):
    def test_sensor_setup(self):
        helper = prepare.PACKAGES / "device-sony-pdx213/pdx213-sensors.sh"
        base = self.work / "loader"
        dest = self.work / "view"
        soc = self.work / "soc"
        soc.mkdir()
        (soc / "revision").write_text("1.0")
        (soc / "soc_id").write_text("434")
        registry = base / "sensors/registry"
        registry.mkdir(parents=True)
        original = "property=android\nfile=stage_id=/sys/devices/platform/HardwareInfo/stage_id\n"
        config = base / "sensors/sns_reg.conf"
        config.write_text(original)
        orientation = registry / "bmi26x_0_platform.orient"
        command = ["sh", helper, base, dest, soc]
        for axes, stage in (("+y -x +z", "PP"), ("+x +y +z", "unknown")):
            orientation.write_text(axes)
            subprocess.run(command, check=True)
            self.assertEqual((dest / "socinfo/stage_id").read_text().strip(), stage)
            self.assertEqual((dest / "socinfo/soc_id").read_text(), "434")
            self.assertTrue((dest / "sensors/registry").samefile(registry))
            self.assertEqual((dest / "sensors/sns_reg.conf").read_text(),
                             "file=stage_id=/sys/devices/soc0/stage_id\n")
            self.assertEqual(config.read_text(), original)
            self.assertEqual(orientation.read_text(), axes)
        orientation.write_text("invalid")
        result = subprocess.run(command, capture_output=True)
        self.assertNotEqual(result.returncode, 0)

    def test_invalid_archive(self):
        archive = self.work / "wrong.zip"
        archive.write_bytes(b"not Sony firmware")
        with self.assertRaisesRegex(ValueError, "v4a"):
            prepare.extract_firmware(archive, self.work)

    def test_reproducible_archive(self):
        for name in prepare.FILES:
            (self.work / name).write_bytes(name.encode())
        original = prepare.make_tar(self.work).read_bytes()
        for name in prepare.FILES:
            (self.work / name).touch()
        self.assertEqual(prepare.make_tar(self.work).read_bytes(), original)

    def test_firmware_loader(self):
        helper = prepare.PACKAGES / "device-sony-pdx213/pdx213-firmware.sh"
        for slot in ("a", "b"):
            with self.subTest(slot=slot):
                base = self.work / slot
                target = base / "target"
                target.mkdir(parents=True)
                for name in ("adsp", "cdsp", "modem", "wlanmdsp"):
                    (target / f"{name}.mbn").touch()
                configs = base / f"mnt/modem_{slot}/image/modem_pr/mcfg/configs"
                configs.mkdir(parents=True)
                board = target / "qcom/sm6350/sony/pdx213"
                if slot == "a":
                    board.parent.mkdir(parents=True)
                    board.symlink_to(target)
                for _ in range(2):
                    result = subprocess.run(["sh", helper, base], check=True, capture_output=True)
                    self.assertEqual(result.stderr, b"")
                    self.assertTrue((board / "modem_pr/mcfg/configs").samefile(configs))

    def test_recipe_checksums(self):
        packages = [prepare.PACKAGES / name for name in prepare.PACKAGE_NAMES]
        for package in [*packages, prepare.MODEM_PACKAGE]:
            recipe = (package / "APKBUILD").read_text()
            for source in package.iterdir():
                if source.name != "APKBUILD":
                    digest = hashlib.sha512(source.read_bytes()).hexdigest()
                    self.assertIn(f"{digest}  {source.name}", recipe.splitlines())


if __name__ == "__main__":
    unittest.main()
