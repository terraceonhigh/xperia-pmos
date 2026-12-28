# Nura for the Sony Xperia 10 III

> **Experimental.** The unlocked XQ-BT52 on baseband `62.2.A.0.533` boots Phosh from slot A. A modem watchdog fault with no SIM installed has been followed by unexpected restarts. Keep another phone for calls.

Build a [Nura v26.12](https://nura.eco/blog/2026/12/18/v26.12-release/) Phosh image for the **XQ-BT52** (`sony-pdx213`, Snapdragon 690 / SM6350). This is an independent port.

The kernel package builds [Linux 7.4](https://www.kernel.org/) with selected Xperia drivers and board files from the [SM6350 tree](https://github.com/sm6350-mainline/linux/tree/v7.3.0-sm6350). Nura still uses the names `pmbootstrap`, `pmaports` and `postmarketos-base`. The device, firmware, kernel and sensor packages live in [device/testing](device/testing) to match Nura's [device categories](https://docs.nura.eco/pmaports/main/packaging/device-categorization.html). `testing` describes the port's support level. The build uses the stable release channel. This port requires manual kernel flashes and hasn't qualified for `community`.

## Hardware checklist

Checks describe tests on a real XQ-BT52 using the development image with AW882xx. An open box means a known issue or a test still needed. The standard image omits the amplifier and development console.

| Checked | Feature | Evidence or open test |
| --- | --- | --- |
| [x] | Fastboot | Unlocked XQ-BT52 detected over USB. |
| [x] | Fastboot transfers | Verified writes to userdata and the slot A boot set. |
| [x] | Linux startup | A signed Lena boot set passed the Sony warning. The phone journal records Linux 7.4 and systemd. |
| [ ] | Stability | With no SIM, the modem watchdog reported `uim` or `uim_2` starvation. Linux restarted even after the modem came back up. See [recovery checks](#verify-and-maintain). |
| [x] | Phosh | Lock screen, unlock and Settings tested. |
| [x] | Processor | Settings → About showed Qualcomm Snapdragon 690 (SM6350). All eight cores reported the model. |
| [x] | Nura boot logo | Green logo seen on device package r17 and again on fresh r19 installs before Phosh. |
| [x] | Display and GPU | 1080×2520. Phoc logged Freedreno FD619, OpenGL ES 3.2 and Mesa 26.3.2. GPU execution counters increased. |
| [ ] | Hardware video decoding | Test separately from desktop rendering. |
| [x] | Touch and feedback | Unlock, typing and stronger vibration confirmed. Touch responded immediately after waking the screen. I²C timeouts still occur while the display is blank. |
| [ ] | Side button | Camera shortcut confirmed on the phone. Remap and Unassigned passed in emulation. Verify a physical press. |
| [x] | Internal UFS | The ext4 root mounted read-write and grew to 101.1 GiB. |
| [ ] | microSD | Test mount, read and eject. |
| [x] | Battery display | Charging state and percentage agreed with UPower in Settings. Capacity is a voltage estimate. |
| [ ] | Battery accuracy | Verify discharge, temperature accuracy and full-charge behavior over a cycle. |
| [x] | USB serial | Authenticated login with the Windows USB serial driver on the development image. |
| [ ] | USB networking | Test Nura's regular USB profile separately. |
| [ ] | USB file transfer | Selecting File Transfer in Settings exposed both MTP and serial on Windows. Verify an actual file transfer. |
| [x] | Wi-Fi | Connected in Phosh. Reconnect after sleep still needs testing. |
| [ ] | Bluetooth | Controller previously appeared. Verify pairing and playback. |
| [x] | Modem detection | ModemManager detected the modem. QMI reported both slots empty. Board A enabled SIM 2 after checking the empty shared microSD tray. |
| [ ] | SIM, data and SMS | No SIM available. Registration and network service untested. |
| [x] | Call-mode switching | Local CallAudio mode selected the mono receiver and Mic1, then returned to the bottom speaker. |
| [ ] | Mobile calls | No two-way modem voice test. The kernel still needs a working voice path. |
| [ ] | Headphones and earpiece | Direct mono and stereo ALSA tests produced clicks or silence. The Settings test was barely audible on kernel r15 and silent on r16 despite corrected Class H timing. Jack detection is unverified. |
| [ ] | Built-in and headset mics | Verify both captures and microphone selection. |
| [x] | Amplifier identification | Sony's recovery kernel detected AW882xx at 0x34 on the test phone. The 0x35 probe failed. |
| [x] | Mono loudspeaker | Bottom speaker heard on AW882xx. FS1958 remains unsupported. |
| [ ] | Enhanced Sound | Both PCM counters advanced in stereo, reversed stereo and dual mono. Audible separation and usable receiver volume remain unverified. |
| [x] | Rotation and light | Confirmed portrait and landscape after axis correction. Live lux and proximity readings returned. |
| [ ] | Compass and GPS | Magnetometer and compass returned values. Heading accuracy and a satellite fix are unverified. |
| [ ] | NFC | NXP controller enumerated as `nfc0` and powered on and off. A real tag still needs testing. |
| [x] | Camera frame delivery | On r17 all three rear sensors and the front sensor each delivered three frames to `cam` under the Phosh account. |
| [ ] | Camera detection at startup | A front sensor timeout on another boot kept all four cameras out of Phosh until the sensor was probed again. |
| [ ] | Rear wide | IMX486, 4032×3016. Verify preview, focus and capture. |
| [ ] | Rear ultrawide | S5K4H7, 3264×2448. Verify preview and capture. |
| [ ] | Rear telephoto | OV8856, 3264×2448. Verify preview, focus and capture. |
| [ ] | Front camera | S5K4H7, 3264×2448. The live preview was very dark. Orientation and capture remain unverified. |
| [ ] | Suspend and wake | Test display, network, charge and touch after wake. |

## Xperia controls

- The lower right button defaults to **Camera** on a fresh Phosh account. Open **Side Button** to choose another app or **Unassigned**. Shortcuts work while unlocked. The default leaves existing user shortcuts alone.
- On the AW882xx build, select the phone loudspeaker in **Settings → Sound**, then open **Enhanced Sound**. Start at low volume with the phone away from your ear. **Stereo** sends left to the earpiece and right to the bottom speaker. **Reversed stereo** swaps those channels. **Dual mono** sends the average of both channels to each output. **Bottom speaker** returns to the normal mono output.
- The **Voice Call** profile excludes paired playback. Nura's call service prefers a connected wired headset or the earpiece for calls and selects the normal media profile afterwards. Select Enhanced Sound again after a call if needed.
- Toggle rotation lock in Phosh quick settings. For light and proximity checks, use `monitor-sensor --light --accel --proximity` on the phone.

## Build from a clone

Use Linux or Ubuntu in WSL2 on x86-64. Keep the **build directory** on the Linux filesystem. The source checkout and Sony ZIP can live on Windows. The build uses a chroot, loop devices and ARM64 emulation. Allow several GB of downloads and space for two kernel source trees.

1. Download [Sony Open Devices Lena v4a](https://opendevices.sony.net/file/download/software-binaries-for-aosp-android-13-0-kernel-4-19-lena-v4a) under Sony's terms. Keep the original ZIP intact. Its Android 13 / 4.19 label describes Sony's release. This port extracts GPU, IPA and amplifier files and runs Linux 7.4.
2. Keep the phone's stock firmware partitions intact. The active slot supplies the modem, DSP, Bluetooth and vendor files. The Sony ZIP alone cannot replace a missing modem partition. See [Sony's Xperia 10 III software information](https://www.sony.de/electronics/support/mobile-phones-tablets-mobile-phones/xperia-10-iii/articles/00293761).
3. Install host tools and build. Choose a fresh directory for each source revision. Enter your own login PIN privately when pmbootstrap prompts.

```bash
sudo apt update
sudo apt install git python3 openssl sudo kpartx e2fsprogs android-sdk-libsparse-utils fastboot device-tree-compiler
git clone https://github.com/ShadowNineX/xperia-pmos.git
cd xperia-pmos
zip="$HOME/Downloads/SW_binaries_for_Xperia_Android_13_4.19_v4a_lena.zip"
work="$HOME/xperia-pmos-builds"
build="$work/release"
bash scripts/build.sh "$zip" "$build"
```

In WSL, set `zip` to `/mnt/c/Users/<Windows-user>/Downloads/SW_binaries_for_Xperia_Android_13_4.19_v4a_lena.zip`. If pmbootstrap needs direct root privileges for WSL mounts, use `sudo bash scripts/build.sh "$zip" "$build"` from the start and keep the same user for retries.

The default **release** profile keeps Nura's regular USB modes and excludes the serial console and development tools. The profile name describes the image contents. This is still an experimental port.

The script fetches pmbootstrap 3.13.1 and v26.12 pmaports, verifies the Sony ZIP and builds the device, firmware, kernel and [modem service](modem/ta-service-pdx213) packages. It creates a raw pmbootstrap pair under `export/`, then packs the Sony layout under **`images/`**. Only use the latter for flashing. Keep `boot.img`, `dtbo.img`, `vbmeta.img` and `sony-pdx213.img` together. The last file is a symlink. To save an independent copy use `cp -L "$build"/images/*.img /path/to/private-directory/`.

The [four cameras](https://www.sony.co.uk/electronics/support/mobile-phones-tablets-mobile-phones/xperia-10-iii/specifications) each have one full-resolution RAW10 mode in this port. The build extracts the wide, ultrawide and front sensor settings locally from the verified Sony ZIP. The telephoto driver uses the Linux 3264×2448 table with the board’s 24 MHz clock. Autofocus and camera tuning are still experimental.

The packer signs both boot partition hashes with a one-time, in-memory RSA key and verifies the manifest. The bootloader stays unlocked. This checks local consistency. It cannot establish publisher identity. For repeat signing use `scripts/pack.py --key` with an external RSA-4096 key path.

Use a **new** build directory after package edits or when switching profiles. The build checks a source digest before resuming. Flash preflight compares the five installed port package versions with this checkout and rejects a mismatch. After a flash, compare `findmnt -no UUID /` on the phone with the UUID printed by the tool.

For a **development** image with a USB login prompt and `pdx213-check`, use a separate directory and one extra flag. Keep the same `build` variable for the flash commands below.

```bash
build="$work/development"
bash scripts/build.sh "$zip" "$build" --development
```

- Set `PDX213_PREPARE_ONLY=1` to download and stage without compiling.
- Add `--aw882xx` only if the handset's actual speaker chip is confirmed as AW882xx at I²C address 0x34. Sony's board files also list FS1958 at 0x35 sharing the reset line. If you are unsure, use the standard build. Selecting an absent chip can prevent all audio from registering.

To reproduce the tested development variant on a confirmed AW882xx handset, start from a new path and use both flags.

```bash
build="$work/dev-aw"
bash scripts/build.sh "$zip" "$build" --development --aw882xx
```

For regular use on this hardware, omit `--development` and use a separate build directory. This keeps the amplifier and excludes test tools.

Keep all builds under the same Linux directory (`$work` above). Use a new child directory for each revision, for example `build="$work/dev-aw-2"`. The build script puts temporary files in `$build/tmp`. Keep the checkout and original Sony ZIP outside the build tree. Before retiring a build, stop its chroots using the same account that built it. For a root build, prefix the command with `sudo` and add `--as-root` before `-c`.

```bash
"$build/pmb/pmbootstrap.py" -c "$build/pmbootstrap.cfg" \
    -p "$build/ports" -w "$build/pmbootstrap" shutdown
```

Check for remaining mounts under that build with `findmnt -rn -o TARGET | grep -F "$build/"`. Keep the build if it is still mounted or contains the only copy of an image you need.

## Fastboot checks and experimental installation

**A full flash destroys all user data and replaces boot, dtbo and vbmeta on the active slot.** Back up first. Keep stock recovery media for the exact model and a stable USB connection. The helper leaves the bootloader lock, verification settings, other slot, calibration and radio partitions alone.

Power off, hold Volume Up and connect USB for fastboot. On Windows, follow [Microsoft's USB passthrough instructions](https://learn.microsoft.com/windows/wsl/connect-usb). Run `usbipd list` and identify the Sony fastboot device (`0fce:0dde`). In administrator PowerShell run `usbipd bind --busid <BUSID>` once. Then run `usbipd attach --wsl --busid <BUSID>`. Reattach after a reconnect if needed.

```bash
# From the repository in Linux. First check images, model, unlock, slot and sizes.
sudo python3 scripts/flash.py "$build/images"
```

For a full install on the spare phone, add `--erase-userdata` to the dry run. The helper writes userdata in sparse chunks, then writes the three signed boot files. If the same slot still carries an unbootable flag, the helper [reactivates that slot](https://source.android.com/docs/core/ota/ab/ab_implement) and checks the result. If any transfer or check fails, stay in fastboot and inspect the error. After all writes succeed, run `sudo fastboot reboot` with only the target phone attached.

Use `--boot-only` only for an existing installation of **that exact userdata image**. Fastboot cannot read back the installed UUID. New builds usually generate a new UUID and may contain different modules. A boot-only update cannot install new packages. Never flash the raw image from `export/` directly.

If Sony rejects the boot, record the exact message and query `fastboot getvar current-slot` and `fastboot getvar slot-unbootable:a` (or `:b`). Do not keep retrying a rejected image. To return to Android, restore matching stock firmware using Sony's supported recovery tools for your device and reinitialize userdata. Switching slots alone cannot restore Android data. Keep the bootloader unlocked while custom images are installed.

## Direct USB console for development

The development image adds a USB CDC ACM login to Nura’s developer, file transfer (MTP) and tethering modes. Choose the mode in Settings. Charging only turns off data, including the console. Switching modes disconnects an open terminal and may change its port number. Reconnect after the phone reappears.

Keep the cable connected after reboot. Fastboot drops and Windows detects a different USB device. Leave that device on Windows when building in WSL.

- On Windows, run `pwsh -File scripts/console.ps1`. The script waits for one matching device. Press Ctrl+] to disconnect.
- On Linux, run `tio /dev/ttyACM0` with the correct port, or use another terminal at 115200 baud.
- Press Enter and sign in as `user` with the PIN chosen during the build. Run `pdx213-check` for a read-only report. Use `passwd` to change any public test PIN before joining a network.

The console works without Wi-Fi or DHCP. It cannot show bootloader logs or very early kernel failures. To opt out of the extra serial interface on a development image, run `sudo touch /etc/pdx213-use-nura-usb` on the phone and reboot. Remove that marker in the phone's terminal and reboot to restore it. Release images have no console hooks.

## Verify and maintain

Run `python3 -m unittest discover -s tests -v` in Linux. Install `device-tree-compiler` to exercise the development and release overlays. The optional ALSA tests need `alsa-utils` and recent `alsa-ucm-conf` files. They use a virtual card and cannot prove that the phone makes sound.

After unlocking Phosh, check `pdx213-check`, `systemctl --failed` and `pactl list short sinks`. The greeter can own the sound card until unlock. Test audio at low volume. Watch for modem restarts for at least 15 minutes before checking SIM registration. Compare uptime and `cat /proc/sys/kernel/random/boot_id` before and after a disconnect. If the boot ID changed, run `sudo pdx213-check` for the previous boot's recovery events. A Wi-Fi connection alone cannot establish modem stability.

With device package `2-r19`, kernel `7.4-r13` logged modem faults at 220 and 357 seconds on separate boots. The shared-tray change in r14 and the memory guards in r15 did not prevent resets at 536 and 452 seconds respectively. On r15 the modem restarted in under a second, then USB dropped and Linux returned with a new boot ID. The r16 audio test ended before a full stability run. Leave automatic modem recovery enabled.

Kernel updates currently require a matched boot image. Do not mix builds or reflash userdata to perform a routine upgrade. AI agents working on the repo should read [docs/ai/README.md](docs/ai/README.md).

Keep Sony binaries, generated images, local credentials, signing keys and unredacted device logs outside Git.
