# Instructions for AI agents working on this port

Read the user's current request, applicable `AGENTS.md` files and the [hardware checklist](../../README.md#hardware-checklist) first. Check `git status --short --branch` and inspect the relevant diff. Preserve changes you didn't make. Do not rely on a previous agent's WSL directory, cached APKs or phone state.

## Establish the scope

- Target Sony Xperia 10 III XQ-BT52, `sony-pdx213`, SM6350. Do not generalize to Xperia 10 II, Lite, 1 III or another regional variant without checking the hardware.
- For a source or documentation task, keep the phone untouched. A build does not authorize a flash. Require explicit permission covering userdata loss and boot writes before any destructive device command. Never assume authorization from this document.
- Do not publish, push, change bootloader lock state, alter verification settings, write calibration or radio partitions, or use a SIM to contact anyone based on a build request.
- Keep Sony payloads, private signing keys, account credentials and raw phone logs outside version control. Redact identifiers from diagnostic summaries. Use the installer prompt for the local PIN. Never put it in a command, transcript, test fixture or commit.

## Locate the source before editing

| Area | Start here | Check the result |
| --- | --- | --- |
| Fetch, stage and build | `scripts/build.sh`, `scripts/prepare.py` | Prepare a fresh Linux directory using the README. Check both upstream Git revisions and the channel. |
| Boot | `device/testing/device-sony-pdx213/{deviceinfo,kernel-cmdline.conf,modules-initfs}`, `scripts/pack.py`, `scripts/pdx213-board.dtso` | Check the export with `scripts/check_images.py`, then use `pack.check_install` on the signed set. |
| Linux | `device/testing/linux-sony-pdx213/APKBUILD`, patches and config | Apply against a clean upstream tree. Build the kernel, modules and both DTBs. Check the packaged module release matches the kernel. |
| Audio | `pdx213-audio.dtsi`, `pdx213-aw882xx.dtsi`, `pdx213.conf`, `HiFi.conf`, `VoiceCall.conf`, `Codec.conf`, `Enhanced.conf`, `pdx213-audio.sh` | Check ALSA card registration, mixer names, UCM resolution and actual playback. Keep call and media priorities separate. |
| Modem | `modem/ta-service-pdx213`, `pdx213-firmware.sh`, `pdx213-modem.dtsi` | Inspect active slot, firmware mounts, remote processors and QMI services. Never write modem calibration. |
| Sensors | `hexagonrpcd-sony-pdx213`, `pdx213-sensors.sh`, `30-pdx213.conf`, `75-pdx213-fastrpc.rules` | Check the read-only loader mounts, board orientation and live proxy values. Do not copy registry contents into logs. |
| Cameras | `scripts/camera_modes.py`, `pdx213-camera.dtsi`, `pdx213-camera.c`, `0010-ov8856-lena.patch` | Verify each ID read, media graph, libcamera enumeration and actual frame delivery separately. |
| Controls | `pdx213-input.dtsi`, `pdx213-feedback.json`, `pdx213-button.py`, `pdx213-sound.py` | Keep Phosh UI changes in the Phosh split package. Test the existing user’s shortcut list stays intact. |
| USB writes | `scripts/flash.py` | Keep the default dry run. Verify model, unlock, slot, sizes and the image pair in the same session. |

Keep `device/testing` aligned with the [Nura packaging rules](https://docs.nura.eco/pmaports/main/packaging/device-categorization.html). Preserve package names and command-line keys used by upstream tools. Do not replace every occurrence of `postmarketos` with `nura`. Keep the port independent of stale worktrees and hand-edited images.

## Make and verify a change

1. Edit tracked sources. If an APK input changed, refresh its SHA-512 entry in **source order**. Do not compute a new hash just to silence an unexplained download failure. For a firmware update verify the new Sony source, update the exact filename, ZIP digest and extracted file list, then regenerate the normalized archive and review the manifest. Bump affected package revisions when replacing a built package.
2. Run `bash -n scripts/build.sh`, `sh -n device/testing/device-sony-pdx213/pdx213-firmware.sh` and `python3 -m unittest discover -s tests -v`. These tests run without proprietary files or USB.
3. Build from the repository following the README. Keep all WSL work under one Linux directory. Give each revision a fresh subdirectory and put extra tools, logs and `TMPDIR` under the same parent. Check host and guest free space before starting. Retire superseded builds only with permission and after checking mounts and loops. Preserve the latest verified build, original downloads and shared caches. Record the two Git revisions, package versions, selected DTB and any compiler warnings that may matter. Never commit generated APKs or an entire pmaports checkout.
4. For kernel changes, use the same pmbootstrap context as the build. With `build` set to the absolute build directory, run the following as its owner. Add `--as-root` before `-c` only if that build was created as root.

```bash
"$build/pmb/pmbootstrap.py" -c "$build/pmbootstrap.cfg" \
    -p "$build/ports" -w "$build/pmbootstrap" kconfig check --categories community linux-sony-pdx213
python3 scripts/check_images.py "$build/export/boot.img" "$build/export/sony-pdx213.img"
PYTHONPATH=scripts python3 -c 'from pathlib import Path; import sys, pack; print(pack.check_install(Path(sys.argv[1])))' "$build/images"
```

5. A passing image check proves some structural properties only. It cannot prove the phone will boot. Stop if the target or images disagree. For authorized firmware work on the test handset, build and flash a fresh matched image after changes. Check package revisions and the root UUID against the new export. Do not test an older image to judge a new fix. Use the physical Volume Up connection to enter fastboot. Keep a recoverable image pair and do not rewrite the other slot as a fallback.
6. Run `git diff --check` and inspect the exact files before staging. Check the staged diff for binaries, credentials, unrelated edits and missing sources. Report what actually ran and any unverified items. Follow the user's Git instructions.

## Diagnose the first failing layer

**Bootloader handoff on XQ-BT52**. This unlocked unit reports baseband `62.2.A.0.533`. Its fastboot implementation rejects the temporary boot command. Slot A reached Linux 7.4 and mounted userdata after packing the Sony Lena v0 layout with the external fixup. Check the actual command line and boot stage before changing offsets. The source pair in `export/` is an intermediate build product. Always flash the signed set from `images/`. Keep slot B intact.

The [Sony Lena configuration](https://github.com/sonyxperiadev/device-sony-lena/blob/master/PlatformConfig.mk) and the user's XQ-BT52 Sailfish package agree on 4096-byte pages, kernel address `0x8000`, ramdisk `0x02000000` and tags `0x01e00000`. Compare with `python3 scripts/inspect_image.py "$build/images/boot.img" /path/to/XQ-BT52.zip`. Do not run a vendor installer for a comparison.

The base DTB uses a wildcard board ID. The overlay supplies `0x1000b 0`. Keep the root phandle, `/__symbols__/pdx213_root` and matching `/__fixups__/pdx213_root` intact. The [Qualcomm reference loader](https://github.com/SHIFTPHONES/android_bootable_bootloader_edk2/blob/sos-3.x/EmbeddedPkg/Library/LibUfdt/ufdt_overlay.c#L226-L243) checks both nodes even when Linux's `fdtoverlay` accepts a path-only target. Test both. A valid local manifest alone cannot establish that the phone will boot.

Repack a checked export offline with `python3 scripts/pack.py "$build/export" "$build/images"`. Add `--development` for the serial profile. The packer uses the Android tools in the native build chroot if they are missing from PATH. On an independent host, provide `mkbootimg`, `mkdtboimg`, `avbtool`, OpenSSL, device-tree-compiler and e2fsprogs. A regenerated manifest has new salts and can have a new signing key, so compare the kernel, DTBO and UUID rather than expecting identical manifest bytes.

Use `--development` and direct USB serial for testing. The default release build must exclude `device-sony-pdx213-devtools-systemd` and its USB overrides. Keep build directories separate. Run `pdx213-check` on the phone for the first read-only check. The package installs it from `device/testing/device-sony-pdx213/pdx213-check.sh`. Avoid printing subscriber or device identifiers. If the console never appears, check the USB IDs and screen state before inferring a kernel fault. A USB network interface alone may come from the initramfs.

Nura's `usb-signaller` owns the USB controller. Keep it running so Phosh can query and switch modes. The development package detaches the initramfs network gadget (18d1:d001) and extends the developer, tethering and MTP mode services with `30-pdx213-console.conf`. The primary function must stay first. NCM is already bound when the service starts. MTP must stay unbound until umtprd prepares FunctionFS. Keep the extra ACM console authenticated and respect charging-only mode. Use `scripts/console.ps1` on Windows and reconnect after a mode switch. Distinguish re-enumeration from reboot by checking `/proc/uptime` and the boot journal. Redact identifiers and keep raw logs out of Git.

```sh
uname -r
findmnt -no SOURCE,FSTYPE /
systemctl --failed --no-pager
systemctl is-active msm-firmware-loader ta-service-pdx213 rmtfs tqftpserv ModemManager
for path in /sys/class/remoteproc/remoteproc*; do
    cat "$path/name" "$path/state"
done
cat /proc/asound/cards /proc/asound/pcm
alsaucm listcards
pactl list short sinks
systemctl is-active hexagonrpcd-adsp-sensorspd iio-sensor-proxy
upower -i /org/freedesktop/UPower/devices/DisplayDevice
```

- **No root filesystem**. Compare the raw ext4 UUID to the command line. Check UFS and PHY built-ins. The workflow produces one ext4 filesystem. Do not try to repair a failed check by editing UUIDs in the boot image.
- **Modem watchdog or UIM failure**. Confirm that `/run/msm-firmware-loader/target/qcom/sm6350/sony/pdx213` resolves `adsp.mbn`, `cdsp.mbn`, `modem.mbn`, `wlanmdsp.mbn` and `modem_pr/mcfg/configs`. The [PDX213 maintainer's modem notes](https://git.erebion.eu/forgejo/erebion/pdx213-temp/src/branch/main/notes/modem.md) associate the watchdog with missing Sony TA service. Confirm the modem is on QRTR node 0, the host exposes services 227–229 and the TA partition has a read-only consumer. Never write TA or dump its contents. Check for `DOG detects stalled initialization` over at least five minutes before testing registration. Working Wi-Fi alone does not establish telephony.
- **No audio**. Check deferred probes, ADSP, SoundWire, WCD937x and the `sm8250` ALSA driver in order. Compare actual `amixer` controls with UCM. Keep the default board free of an unconfirmed amplifier. Sony describes two parts sharing reset. Require positive hardware evidence for AW882xx at 0x34 before selecting that tree. Never drive both reset paths. Check the earpiece and jack at low volume and respect microphone privacy.
- **Late modem crash**. Separate `uim_2` starvation from early firmware initialization failures. Compare `journalctl -k -b -1 -o short-monotonic` with the ModemManager and rmtfs journals. With authorized USB access check `sudo qmicli -p -d qrtr://0 --dms-get-operating-mode`, `nmcli -t -f WWAN,WWAN-HW radio` and the presence of `rmnet_ipa0`. Observe for at least 15 minutes. Both empty slots can answer while DMS says `shutting-down`. Forcing the radio online at startup did not prevent the watchdog fault. Leave radio policy and SIM selection to Nura.
- **Recovery**. Run `sh tests/check_recovery.sh /path/to/patched/linux-7.4` with a host C compiler to exercise GLINK sends and QRTR discovery with simulated transport failures. For hardware tests, compare the kernel boot ID and uptime, then check whether the modem returns to `running` and answers QMI again. Look for `recovery:` in the kernel journal and run `sudo pdx213-check` for the previous boot. A missing last message can also mean the journal did not flush. A modem restart and a Linux reboot are different failures. Do not trigger a crash or disable the watchdog to test recovery.
- **Shared tray**. Run `sh tests/check_tray.sh /path/to/patched/linux-7.4`. On board A, [Sony's MMC code](https://github.com/sonyxperiadev/kernel-copyleft/blob/2c66e38b25a58ce864c755339730ca394c38121c/drivers/mmc/core/core.c#L3593-L3600) enables SIM 2 detection after an unsuccessful SD probe with the tray closed. Our patch waits for card probing to finish and requires a working card-detect IRQ. Check only the `pcb_board_id` argument, then inspect `sudo grep -E 'gpio(51|78|82|94)[[:space:]]*:' /sys/kernel/debug/gpio`. With an empty closed tray on A, expect tray detect (94) and SIM 2 enable (51) high. The [Sony driver](https://github.com/sonyxperiadev/kernel-copyleft/blob/2c66e38b25a58ce864c755339730ca394c38121c/drivers/misc/sony_ext_uim_ctrl.c) varies by board revision. Do not force the lines or infer registration from their levels. Verify real SIM and microSD behavior separately.
- **No sensors**. The loader provides stock DSP and registry files. The helper creates only a runtime view in `/run/pdx213-sensors`. The stage name selects an orientation group and does not measure the board revision. Keep the extra FastRPC file mapping limited to `sns_reg_version`. Check `monitor-sensor --light --accel --proximity` after the SSC startup retries. Confirm both portrait and landscape with the user.
- **Black screen**. Inspect `/run/pdx213-plymouth.log` and `/run/pdx213-display.log` locally on a development build. Verify `plymouth.splash=pdx213`, both themes, the GPU firmware, `hooks/10-pdx213-splash.sh` and `hooks-cleanup/30-pdx213-plymouth.sh` in the boot image. On r17 the fbcon off/on transition and dedicated tty2 produced a visible logo. Check for tty2 before the root switch and tty7 once Phosh is ready. A working renderer on tty1 previously logged successful redraws throughout a black screen. Confirm the physical display as well.
- **Audio checks**. Unlock Phosh first. The greeter can hold the sound card. MultiMedia1 drives the WCD, MultiMedia2 captures, and MultiMedia3 drives the optional AW882xx. Check `systemctl --user status pdx213-audio` and sample `hw_ptr` twice while playing silence in each mode. A stalled stream can still say RUNNING. Use `/proc/asound/card0/pcm0p/sub0/status` for the earpiece and `pcm2p` for the bottom. The AW882xx switch reports zero for On. Keep the phone away from ears during low-volume checks. Do not record a microphone, place calls or access location without consent. Local CallAudio mode changes prove routing only. The kernel lacks a verified cellular voice PCM for q6voiced.
- **Camera**. The first login selects `org.gnome.Snapshot.desktop` for an unused shortcut list. Check the shortcut separately from capture. The development image includes `media-ctl -p`, `v4l2-ctl --list-devices` and `cam -l`. Check the kernel log for a failed CCI probe first. One missing remote endpoint can block registration of the whole graph. Ask before capturing frames. Test each lens separately and keep personal images out of logs.

### Distinguish a modem recovery from a phone restart

On the development image compare boot IDs and uptime across a disconnect. Check both watchdog task names. The summary in `pdx213-check` only matches `uim_2`. Limit the output to event names and timestamps.

```sh
sudo journalctl -k -b -1 -o short-monotonic --no-pager |
    awk '/Task starvation: uim(_2)?,/ {print $1, $2, "UIM watchdog"}
         /recovery: PAS shutdown returned/ {print $1, $2, "PAS result", $NF}
         /remote processor modem is now up/ {print $1, $2, "modem up"}'
sudo cat /sys/class/rmtfs/qcom_rmtfs_mem1/phys_addr /sys/class/rmtfs/qcom_rmtfs_mem1/size
```

The [Sony driver](https://github.com/sonyxperiadev/kernel-copyleft/blob/2c66e38b25a58ce864c755339730ca394c38121c/drivers/uio/msm_sharedmem/msm_sharedmem.c#L156-L178) leaves a page on each side. Expect a reservation starting at `0xfe900000` of size `0x282000`. The modem sees `0xfe901000` and `0x280000`. On kernel r15 those values were correct and a reset still followed a successful PAS shutdown and modem restart.

Development images from Linux package r16 set `ramoops/max-reason` to 4. Check only the reason header of the newest matching `dmesg-ramoops-*` in `/sys/fs/pstore` or `/var/lib/systemd/pstore`. An Emergency or Shutdown record helps identify a Linux restart path. A missing record is inconclusive. Keep raw logs private. Release builds retain the kernel default.

### Verify receiver timing separately from sound

Select the standalone earpiece after unlocking. While a stream runs, inspect the RX controller under `/sys/kernel/debug/soundwire`. Identify the WCD9370 RX endpoint ending in `:4`. Check the active bank using its DP2 channel enable (`220` or `230`). On this phone the controller showed `0x63` at `0x1234` and `0x1274`. The codec should show `0x36` at `226` and `236` because it packs start and stop in the reverse order. Both sides then select slots 3–6.

Linux package r16 corrected both codec banks from `0x0f` to `0x36`. The Settings test still produced no sound. Do not mark the earpiece, stereo or call audio as working from these registers or advancing PCM counters. Keep receiver gain unchanged during diagnosis. Check for transport errors under the RX controller separately from TX errors.

### Camera wiring

The pin numbers and bus mappings come from Sony's Lena board description and the v4a module settings. All four sensors use 24 MHz MCLK and four data lanes. The camera power enable on TLMM58 is shared. Let the regulator framework track users. Keep calibration, actuator and EEPROM data untouched.

| Lens | Sensor | CCI controller / master | Linux I²C address | PHY / MCLK | Reset GPIO | Link MHz |
| --- | --- | --- | --- | --- | --- | --- |
| Wide | IMX486 | 0 / 0 | 0x1a | 0 | 34 | 510 |
| Ultrawide | S5K4H7 | 0 / 1 | 0x2d | 1 | 35 | 362 |
| Telephoto | OV8856 | 1 / 0 | 0x36 | 2 | 36 | 360 |
| Front | S5K4H7 | 1 / 1 | 0x10 | 3 | 37 | 362 |

Keep the v4a ZIP hash check ahead of extraction. `camera_modes.py` reads the Chromatix section directory and follows references to the full-resolution settings. Its private output consists of 16-bit big-endian addresses, one value byte and a delay byte in milliseconds. The local driver reads each sensor ID before sending writes. The OV8856 uses the kernel table instead.

Update the README checklist only from evidence for the current image. Separate compiled, packaged, booted, enumerated and physically tested results. Record regressions and what remains unknown. Keep this directory focused on instructions for future agents.
