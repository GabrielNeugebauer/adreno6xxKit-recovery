#!/bin/sh
# Rebuilds lpswap and the e2fsprogs tools as static arm64 programs. Run inside src/.  Needs: NDK=/path/to/android-ndk-r28c
set -e
: "${NDK:?set NDK to the Android NDK folder}"; T=$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin; V=1.47.2
"$T/aarch64-linux-android30-clang" -O2 -s -static -o ../lpswap lpswap.c
[ -f e2fsprogs-$V.tar.xz ] || curl -fLO https://mirrors.edge.kernel.org/pub/linux/kernel/people/tytso/e2fsprogs/v$V/e2fsprogs-$V.tar.xz
echo "08242e64ca0e8194d9c1caad49762b19209a06318199b63ce74ae4ef2d74e63c  e2fsprogs-$V.tar.xz" | sha256sum -c
rm -rf build; mkdir build; tar xf e2fsprogs-$V.tar.xz -C build; patch -p1 -d build/e2fsprogs-$V < e2fsprogs-$V-no-hole-detection.patch
mkdir build/o; cd build/o
CC=$T/aarch64-linux-android30-clang AR=$T/llvm-ar RANLIB=$T/llvm-ranlib STRIP=$T/llvm-strip CFLAGS=-O2 LDFLAGS=-static ../e2fsprogs-$V/configure \
  --host=aarch64-linux-android --disable-nls --disable-uuidd --disable-fuse2fs --disable-elf-shlibs --disable-tdb --disable-fsck --disable-defrag --disable-e2initrd-helper --without-libarchive
make libs; make -C e2fsck e2fsck; make -C resize resize2fs; make -C debugfs debugfs
for f in e2fsck/e2fsck resize/resize2fs debugfs/debugfs; do "$T/llvm-strip" -o "../../../bin/$(basename $f)" $f; done
