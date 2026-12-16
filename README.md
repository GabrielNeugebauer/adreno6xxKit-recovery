# adreno6xxKit for recovery

Developer: [@GabrielNeugebauer](https://github.com/GabrielNeugebauer)

Flash **Adreno 819.0 OpenGL/OpenCL + Mesa Turnip 26.3.2 Vulkan** into the real `/vendor` from a recovery, with an UNDO zip.
To do it from a PC instead, see the [PC kit](https://github.com/GabrielNeugebauer/adreno6xxKit-Mesa-26.3.2-adreno819drivers).

## Status
| | |
|---|---|
| Redmi Note 12 Pro 4G (`sweet2`), crDroid 13.1 / Android 17, **crDroid recovery** | Install and UNDO tested on a real phone |
| **OrangeFox** | Only tested with its tools on a copy of the partitions. **Not flashed in a real one yet** |
| A ROM update after installing | Not tested yet |
| Any other phone | Not tested, and refused by the release zips |

This changes a system partition, at your own risk. Keep the **full ZIP of your current ROM** ready. Never choose "Format data".

## What you need
- `adreno6xxKit-recovery-install.zip` and `adreno6xxKit-recovery-UNDO.zip` from [Releases](../../releases).
- The Adreno `V819.0-[full].zip`. It is Qualcomm's driver, so it is **not** in these zips. Only this exact file is accepted:
  68988094 bytes, SHA-256 `c1e7831be9c1c877c33e0bd9c6d6f5d5fca4b4b9b31aa999c79a3dd6e37e415c`.
- Android 15 or newer, ext4 `/vendor`, verified boot off, no A/B slots, about 1.2 GB free in `super`. The zip checks all of this first.

## OrangeFox
1. Put `V819.0-[full].zip` in `Download`, or on a microSD/USB drive.
2. Flash `adreno6xxKit-recovery-install.zip`.
3. `DONE`: reboot. `STOPPED`: read the message before you reboot.

If OrangeFox can read internal storage, a copy of your original `/vendor` is also saved in `adreno6xx-backup/`.

## crDroid recovery
It cannot read internal storage. Put `V819.0-[full].zip` in the main folder of a microSD/USB drive (not tested yet), or use `adb sideload` (tested),
which needs the 819 file inside the zip. Make that zip on a Linux PC, for your own phone only:

1. Clone this repo. Put `V819.0-[full].zip` and `Turnip-26.3.2-system.zip` (from the PC kit's Releases) in `inputs/`.
2. `./build_zip.py --with-819`
3. On the phone: Apply update → Apply from ADB. Then: `adb sideload out/adreno6xxKit-recovery-install-WITH-819-private.zip`
4. The zip is not signed by the ROM, so choose **Install anyway**. Wait for `DONE`, then reboot.

Disable any GPU driver module in KernelSU/Magisk.

## Going back
Flash `adreno6xxKit-recovery-UNDO.zip`. If that does not work, flash the same full ROM zip again, without wiping.

## After every ROM update
The update brings back the stock `/vendor`. Flash the ROM, reboot to recovery again, then flash the install zip again.

## How it works
1. Checks the phone, GPU, Android version, verified boot, file system and free space.
2. Copies `/vendor` to free space in `super` and puts the drivers in that copy. The tools can only see that copy.
3. Checks every written file, then switches the partition table to the new copy.

The original `/vendor` is never written to. It stays in `super` as `vendor_stock`, and UNDO checks it and switches back. Apps and data are not touched.

## Other phones
The zips only accept phones in their list. To try another Adreno 6xx phone: `./build_zip.py --allow "sweet2 codename"`.
It may not boot. Do this only if you know how to restore your ROM.

## Source and licenses
- `update-binary`: the installer. `src/lpswap.c`: the partition table tool.
- `bin/`: `debugfs`, `e2fsck` and `resize2fs` from e2fsprogs 1.47.2 (GPL-2.0), with the patch in `src/`. Its source is attached to the release, and `src/build.sh` rebuilds the tools.
- Turnip is part of [Mesa](https://mesa3d.org) (MIT).
