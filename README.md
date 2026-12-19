# adreno6xxKit for recovery

Developer: [@GabrielNeugebauer](https://github.com/GabrielNeugebauer)

Flash **Adreno 819.0 OpenGL/OpenCL + Mesa Turnip 26.3.2 Vulkan** into the real `/vendor` from a recovery, with an UNDO zip.
To do it from a PC instead, see the [PC kit](https://github.com/GabrielNeugebauer/adreno6xxKit-Mesa-26.3.2-adreno819drivers).

## Status
| | |
|---|---|
| Redmi Note 12 Pro 4G (`sweet2`), crDroid 13.1 / Android 17, **crDroid recovery** | Install and UNDO tested on a real phone |
| `sweet2`, **OrangeFox** | Install tested by a community member |
| Redmi Note 10 Pro (`sweet`) | Accepted since V1.1, not tested yet. Needs a ROM with an ext4 `/vendor`: crDroid for Android 17 is set to build it as EROFS on `sweet`, which the zip refuses |
| A ROM update after installing | Not tested yet |
| Any other phone | Not tested, and refused by the release zips |

This changes a system partition, at your own risk. Keep the **full ZIP of your current ROM** ready. Never choose "Format data".

## What you need
From [Releases](../../releases):
- `adreno6xxKit-recovery-install-full.zip`: installs everything. The Adreno 819 driver and Turnip are already inside.
- `adreno6xxKit-recovery-UNDO.zip`: puts your original `/vendor` back.

Your phone needs Android 15 or newer, an ext4 `/vendor`, verified boot off, no A/B slots and about 1.2 GB free in `super`.
The zip checks all of this before it switches to the new `/vendor`.

**First, disable any GPU driver module in KernelSU/Magisk.**

## OrangeFox
1. Copy both zips to the phone.
2. Flash `adreno6xxKit-recovery-install-full.zip`.
3. `DONE`: reboot. `STOPPED`: read the message before you reboot.

If OrangeFox can read internal storage, a copy of your original `/vendor` is also saved in `adreno6xx-backup/`.

## crDroid recovery
1. On the phone: Apply update → Apply from ADB.
2. On the PC: `adb sideload adreno6xxKit-recovery-install-full.zip`
3. The zip is not signed by the ROM, so choose **Install anyway**. Wait for `DONE`, then reboot.

To undo, sideload `adreno6xxKit-recovery-UNDO.zip` the same way.

## Going back
Flash `adreno6xxKit-recovery-UNDO.zip`. If that does not work, flash the same full ROM zip again, without wiping.

## After every ROM update
The update brings back the stock `/vendor`. Flash the ROM, reboot to recovery again, then flash the install zip again.

## How it works
1. Checks the phone, GPU, Android version, verified boot, file system and free space.
2. Copies `/vendor` to free space in `super` and puts the drivers in that copy. The tools can only see that copy.
3. Checks every written file, then switches the partition table to the new copy.

The original `/vendor` is never written to. It stays in `super` as `vendor_stock`, and UNDO checks it and switches back. Apps and data are not touched.

## Build the zips yourself
Only needed to change something. On a Linux PC, clone this repo and put these two files in `inputs/`:
- `Turnip-26.3.2-system.zip`, from the [PC kit's Releases](https://github.com/GabrielNeugebauer/adreno6xxKit-Mesa-26.3.2-adreno819drivers/releases).
- `V819.0-[full].zip`: 68988094 bytes, SHA-256 `c1e7831be9c1c877c33e0bd9c6d6f5d5fca4b4b9b31aa999c79a3dd6e37e415c`. Only this exact file is accepted.

Then run `./build_zip.py --with-819`. The zips are written to `out/`.
Without `--with-819` you get a small zip that looks for `V819.0-[full].zip` in the phone's `Download` folder or on a microSD/USB drive.

## Other phones
The zips only accept phones in their list. To try another Adreno 6xx phone, build with `./build_zip.py --with-819 --allow "sweet2 sweet codename"`.
It may not boot. Do this only if you know how to restore your ROM.

## Source and licenses
- `update-binary`: the installer. `src/lpswap.c`: the partition table tool.
- `bin/`: `debugfs`, `e2fsck` and `resize2fs` from e2fsprogs 1.47.2 (GPL-2.0), with the patch in `src/`. Its source is attached to the release, and `src/build.sh` rebuilds the tools.
- Turnip is part of [Mesa](https://mesa3d.org) (MIT).
- The Adreno 819 driver files inside the install zip belong to Qualcomm. They are not open source and not covered by the licenses above.
