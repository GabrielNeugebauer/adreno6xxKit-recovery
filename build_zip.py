#!/usr/bin/env python3
"""Build the recovery zips.   ./build_zip.py [--with-819] [--allow "sweet2 sweet other"]
 install zip : drivers are read from the user's own V819.0 [full] zip found on the phone
 --with-819  : also puts that zip inside (the "full" zip), needed for adb sideload. Those driver files belong to Qualcomm.
 undo zip    : puts the original /vendor back"""
import argparse, hashlib, importlib.util, os, zipfile
H = os.path.dirname(os.path.abspath(__file__)); K = H if os.path.exists(os.path.join(H, 'adreno819.py')) else os.path.join(H, '..', 'vendor-build')
s = importlib.util.spec_from_file_location('kit', os.path.join(K, 'adreno819.py')); kit = importlib.util.module_from_spec(s); s.loader.exec_module(kit)
p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument('--with-819', action='store_true'); p.add_argument('--allow', default='sweet2 sweet'); a = p.parse_args()
drv, tur, so, ver = kit.find_inputs(); sha = lambda b: hashlib.sha256(b).hexdigest()
if kit.sha(drv) != kit.DRV_SHA: kit.die('not the tested 819 zip.')
files, libs = [f'{sha(so)} turnip.so /lib64/hw/vulkan.adreno.so'], set()
with zipfile.ZipFile(drv) as z:
    for abi in ('lib64', 'lib'):
        names = kit.COMMON + (['hw/vulkan.adreno.so'] if abi == 'lib' else [])
        for f in names:
            b = z.read(f'system/vendor/{abi}/{f}'); files.append(f'{sha(b)} system/vendor/{abi}/{f} /{abi}/{f}')
            libs |= {l for l in kit.needed(b) if l.startswith(('vendor.qti.', 'libgralloc', 'android.hardware.graphics.mapper'))} - {os.path.basename(x) for x in names}
cfg = lambda mode: f'MODE={mode}\nALLOW="{a.allow}"\nDRV_SIZE={kit.DRV_SIZE}\nDRV_SHA={kit.DRV_SHA}\nTURNIP_VER={ver}\n'
def make(name, mode):
    out = os.path.join(H, 'out', name); os.makedirs(os.path.dirname(out), exist_ok=True)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        def add(n, b, x=0o644, c=zipfile.ZIP_DEFLATED): i = zipfile.ZipInfo(n, (2026, 1, 1, 0, 0, 0)); i.external_attr = x << 16; z.writestr(i, b, c)
        rd = lambda f: open(os.path.join(H, f), 'rb').read()
        add('META-INF/com/google/android/update-binary', rd('update-binary'), 0o755); add('META-INF/com/google/android/updater-script', b'# shell installer, see update-binary\n')
        for t in ('lpswap', 'debugfs', 'e2fsck', 'resize2fs'): add('bin/' + t, rd('lpswap' if t == 'lpswap' else 'bin/' + t), 0o755)
        add('kit/config', cfg(mode)); add('kit/files', '\n'.join(files) + '\n'); add('kit/libs', '\n'.join(sorted(libs)) + '\n')
        if mode == 'install':
            add('kit/turnip.so', so)
            if a.with_819: add('inputs/V819.0-full.zip', open(drv, 'rb').read(), c=zipfile.ZIP_STORED)
    print(f'{out}  {os.path.getsize(out) / 1e6:.1f} MB')
make(f'adreno6xxKit-recovery-install{"-full" if a.with_819 else ""}.zip', 'install'); make('adreno6xxKit-recovery-UNDO.zip', 'undo')
