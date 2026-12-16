#!/usr/bin/env python3
"""Put Adreno 819.0 OpenGL/OpenCL + Mesa Turnip (64-bit Vulkan) into the real
/vendor of a phone with an Adreno 6xx GPU and an ext4 /vendor in a dynamic partition.
Tested on ONE phone (sweet2, Adreno 618). Others get a warning and an extra confirmation.

  ./adreno819.py install   ONE STEP: build + flash + check after boot
  ./adreno819.py build     read-only for the phone: back up /vendor, build new image
  ./adreno819.py flash     flash the newest build through fastbootd (asks first)
  ./adreno819.py restore   flash the untouched backup of that build (asks first)

Run `install` again after every ROM update, or to change the Turnip version. Images belong to ONE phone + ROM build:
share this script, never the images."""
import argparse, glob, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time, urllib.request, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
INPUTS, BUILDS = os.path.join(HERE, 'inputs'), os.path.join(HERE, 'builds')
TESTED = {'sweet2'}                       # phones where the result was really flashed and checked
FD6 = {605, 608, 610, 612, 615, 616, 618, 619, 620, 621, 623, 630, 640, 650, 660, 663, 680, 690}   # Adreno 6xx known to both drivers
DRV_SIZE, DRV_SHA = 68988094, 'c1e7831be9c1c877c33e0bd9c6d6f5d5fca4b4b9b31aa999c79a3dd6e37e415c'   # the tested V819.0-[full].zip
DRV_URL = ''                               # optional direct link to that zip; or put the link in inputs/819-url.txt
GROW = 128 << 20
MARKER = '/etc/adreno819.txt'
SPHAL = 'u:object_r:same_process_hal_file:s0'
CONFIG = 'u:object_r:vendor_configs_file:s0'
VKXML = '/etc/permissions/android.hardware.vulkan.version.xml'
COMMON = ['egl/eglSubDriverAndroid.so', 'egl/libEGL_adreno.so', 'egl/libGLESv1_CM_adreno.so',
          'egl/libGLESv2_adreno.so', 'egl/libq3dtools_adreno.so', 'egl/libq3dtools_esx.so',
          'libCB.so', 'libOpenCL.so', 'libOpenCL_adreno.so', 'libadreno_compiler_cl.so',
          'libadreno_utils.so', 'libgsl.so', 'libllvm-glnext.so', 'libllvm-qcom.so', 'libllvm-qgl.so']

def die(m): sys.exit('\nSTOP: ' + m)
def say(m): print('* ' + m, flush=True)
def tool(n, extra=()):
    for c in [shutil.which(n), *extra, f'/usr/sbin/{n}', f'/sbin/{n}']:
        if c and os.path.exists(c): return c
    die(f'{n} not found. Install e2fsprogs and Android platform-tools.')
SDK = os.path.expanduser('~/Android/Sdk/platform-tools/')
ADB = FB = None
def run(*a, ok=(0,), **k):
    r = subprocess.run(a, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **k)
    out = r.stdout.decode('utf-8', 'replace')
    if r.returncode not in ok: die(f'{" ".join(a)[:200]}\nfailed ({r.returncode}):\n{out[-1500:]}')
    return out
def root(cmd): return run(ADB, 'shell', f"su -c '{cmd}'").strip()
def prop(p): return run(ADB, 'shell', f'getprop {p}').strip()
def part(): return 'vendor' + prop('ro.boot.slot_suffix')      # vendor, or vendor_a / vendor_b on A/B phones
def device(): return prop('ro.product.vendor.device') or prop('ro.product.device')
def rom_id(): return f"{prop('ro.build.version.incremental')} ({prop('ro.system.build.date.utc') or prop('ro.build.date.utc')})"
def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 22), b''): h.update(b)
    return h.hexdigest()
def dbg(img, req): return subprocess.run([tool('debugfs'), '-R', req, img], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
def dbg_batch(img, lines, write=False):
    with tempfile.NamedTemporaryFile('w', suffix='.cmd', delete=False) as t: t.write('\n'.join(lines) + '\n')
    try: return run(tool('debugfs'), *(['-w'] if write else []), '-f', t.name, img)
    finally: os.unlink(t.name)

def phone_checks():
    if run(ADB, 'get-state', ok=(0, 1)).strip() != 'device': die('connect one phone with USB debugging, unlocked and authorised.')
    if not root('id').startswith('uid=0'): die('root for "Shell" is needed (grant it in KernelSU/Magisk).')
    gpu = root('cat /sys/class/kgsl/kgsl-3d0/gpu_model 2>/dev/null; true'); n = re.search(r'Adreno\D*(\d{3})', gpu)
    if not n: die(f'cannot read an Adreno GPU model (got "{gpu}").')
    if int(n[1]) not in FD6: die(f'Adreno {n[1]} is not supported by this kit (only Adreno 6xx: {", ".join(map(str, sorted(FD6)))}).')
    if int(prop('ro.build.version.sdk')) < 35: die('needs Android 15 or newer.')
    if prop('ro.hardware.egl') != 'adreno': die('this ROM does not use the Qualcomm OpenGL driver (ro.hardware.egl is not "adreno").')
    if prop('ro.hardware.vulkan') not in ('adreno', ''): die(f'this ROM loads vulkan.{prop("ro.hardware.vulkan")}.so, not vulkan.adreno.so; not supported.')
    mnt = [l.split() for l in root('cat /proc/mounts').splitlines() if l.split()[1:2] == ['/vendor']]
    if not mnt: die('/vendor is not a separate partition here.')
    if mnt[0][2] != 'ext4': die(f'/vendor is {mnt[0][2]}. Only ext4 can be changed by this kit (EROFS images are read-only by design).')
    vb = root(f'od -An -tx1 -j120 -N4 /dev/block/by-name/vbmeta{prop("ro.boot.slot_suffix")} 2>/dev/null; true').replace(' ', '')
    if len(vb) != 8: die('cannot read the vbmeta flags, so it is unknown if a modified /vendor would boot.')
    if int(vb, 16) & 3 == 0: die('verified boot is still enforced by vbmeta; a modified /vendor would not boot.')
    node = root(f'readlink -f /dev/block/mapper/{part()}')
    if mnt[0][0] not in (node, f'/dev/block/mapper/{part()}'): die('/vendor is not mounted straight from its partition (verity?).')
    if device() not in TESTED: say(f'WARNING: {device()} (Adreno {n[1]}) has never been tested with this kit.')
    return node

def tree(img):
    """path -> (metadata, sha256 | link target) for every inode in the image"""
    tmp = tempfile.mkdtemp(prefix='v819_')
    try:
        subprocess.run([tool('debugfs'), '-R', f'rdump / {tmp}', img], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        paths = []
        for r, ds, fs in os.walk(tmp):
            for n in ds + fs: paths.append(os.path.join(r, n)[len(tmp):])
        paths = ['/'] + sorted(paths); out = dbg_batch(img, [f'stat "{p}"' for p in paths])
        parts = re.split(r'^debugfs: stat "(.*)"\n', out, flags=re.M)[1:]
        res = {}
        for p, st in zip(parts[::2], parts[1::2]):
            m = re.search(r'Type: (\S+(?: \S+)?)\s+Mode:\s+(\d+)', st); o = re.search(r'User:\s+(\d+)\s+Group:\s+(\d+)', st)
            if not m or not o: die(f'cannot read metadata of {p}')
            ea = tuple(sorted(x.strip() for x in st.split('Extended attributes:')[1].split('EXTENTS:')[0].splitlines() if ' = ' in x)) if 'Extended attributes:' in st else ()
            f = tmp + p
            c = os.readlink(f) if os.path.islink(f) else sha(f) if os.path.isfile(f) else ''
            res[p] = ((m[1], m[2], o[1], o[2], ea), c)
        if len(res) != len(paths): die('incomplete file listing')
        return res
    finally: shutil.rmtree(tmp, ignore_errors=True)

def turnip_so(z):
    """(driver bytes, Mesa version) if this zip holds a Turnip driver, else None. Module and emulator (meta.json) zips both work."""
    with zipfile.ZipFile(z) as f:
        n = f.namelist(); pick = [x for x in ('system/vendor/lib64/hw/vulkan.adreno.so', 'vendor/lib64/hw/vulkan.adreno.so') if x in n][:1]
        for x in pick or [x for x in n if x.endswith('.so')]:
            b = f.read(x)
            if b[:5] == b'\x7fELF\x02' and b[18:20] == b'\xb7\x00' and b'turnip' in b.lower() and b'\0HMI\0' in b:
                v = re.search(rb'Mesa (\d+\.\d+\.\d+[\w.-]*)', b); return b, v[1].decode() if v else 'unknown version'

def needed(b):
    """DT_NEEDED names of an ELF file (32 or 64 bit, little endian)"""
    w = 8 if b[4] == 2 else 4; u = lambda o, k: int.from_bytes(b[o:o + k], 'little')
    off, size, num = (u(40, 8), u(58, 2), u(60, 2)) if w == 8 else (u(32, 4), u(46, 2), u(48, 2))
    sec = [off + k * size for k in range(num)]; fld = lambda h, k: u(h + (8 + 8 * (k - 1) if w == 8 else 4 * (k + 1)), w)   # k: 1 flags 2 addr 3 offset 4 size
    for h in sec:
        if u(h + 4, 4) == 6:
            st = fld(sec[u(h + (40 if w == 8 else 24), 4)], 3); o, n = fld(h, 3), fld(h, 4); res = []
            for e in range(o, o + n, 2 * w):
                if u(e, w) == 1: a = st + u(e + w, w); res.append(b[a:b.index(b'\0', a)].decode())
                if u(e, w) == 0: break
            return res
    return []

def fetch_819():
    """No 819 zip in inputs/: take the tested one from ~/Downloads, or from a link. Only the exact tested file is accepted."""
    dst = os.path.join(INPUTS, 'V819.0-full.zip')
    for base in ('~/Downloads', '~/Transferências', '~'):
        for z in sorted(glob.glob(os.path.join(os.path.expanduser(base), '*.zip')) + glob.glob(os.path.join(os.path.expanduser(base), 'Telegram*', '*.zip'))):
            if os.path.getsize(z) == DRV_SIZE and sha(z) == DRV_SHA:
                say(f'found the 819 zip: {z}'); shutil.copyfile(z, dst); return
    f = os.path.join(INPUTS, '819-url.txt'); url = open(f).read().strip() if os.path.exists(f) else DRV_URL
    if not url: return
    say(f'downloading the 819 zip from {url}')
    try:
        with urllib.request.urlopen(url, timeout=60) as r, open(dst + '.part', 'wb') as o: shutil.copyfileobj(r, o)
    except (OSError, ValueError) as e: die(f'download failed: {e}')
    if sha(dst + '.part') != DRV_SHA: os.unlink(dst + '.part'); die('the downloaded file is not the tested 819 zip; it was deleted.')
    os.rename(dst + '.part', dst)

def find_inputs():
    def has819(z):
        with zipfile.ZipFile(z) as f: return 'system/vendor/lib64/egl/libGLESv2_adreno.so' in f.namelist()
    if not any(has819(z) for z in glob.glob(os.path.join(INPUTS, '*.zip'))): fetch_819()
    drv, tur = [], []
    for z in sorted(glob.glob(os.path.join(INPUTS, '*.zip'))):
        with zipfile.ZipFile(z) as f:
            g = 'system/vendor/lib64/egl/libGLESv2_adreno.so'
            if g in f.namelist():
                if b'V@0819.0' in f.read(g): drv.append(z)
                continue
        t = turnip_so(z)
        if t: tur.append((z, *t))
    if len(drv) != 1: die(f'put exactly one Adreno V819.0 [full] zip in {INPUTS} or ~/Downloads (found {len(drv)})')
    if len(tur) != 1: die(f'put exactly one Turnip zip in {INPUTS} (found {len(tur)}: {", ".join(os.path.basename(x[0]) for x in tur) or "none"})')
    z, so, ver = tur[0]
    # Builds made to be loaded inside one app carry empty stand-ins for these Android libraries.
    miss = [l for l in ('libhardware.so', 'libnativewindow.so', 'libsync.so') if b'\0' + l.encode() + b'\0' not in so]
    if miss: die(f'{os.path.basename(z)} (Mesa {ver}) is built only for loading inside an app: it does not link {", ".join(miss)}.\nAs a system driver it can crash apps or break video and camera. Use a system (Magisk/KernelSU type) build.')
    return drv[0], z, so, ver

def phone_hash(node, size): return root(f'head -c {size} {node} | sha256sum').split()[0]
def saved_stock(node):
    """Build whose image is on the phone right now, so its verified stock backup can be reused."""
    for j in sorted(glob.glob(os.path.join(BUILDS, '*', 'build.json')), reverse=True):
        m = json.load(open(j)); st = os.path.join(os.path.dirname(j), 'vendor-stock.img')
        if m['serial'] == prop('ro.serialno') and m['rom'] == rom_id() and os.path.exists(st) and phone_hash(node, m['new_size']) == m['new_sha']:
            if sha(st) != m['stock_sha']: die(f'the stock backup in {os.path.dirname(j)} is damaged.')
            return st, m
    die('/vendor on the phone already contains 819, but no matching build with its stock backup is in builds/.\nRun "restore" where that build is, or reflash the ROM, then try again.')

def build(a):
    drv, tur, tso, tver = find_inputs(); say(f'driver: {os.path.basename(drv)}'); say(f'turnip: Mesa {tver} ({os.path.basename(tur)})')
    node = phone_checks()
    if shutil.disk_usage(HERE).free < 8 << 30: die('need about 8 GB free on this PC.')
    d = os.path.join(BUILDS, time.strftime('%Y%m%d-%H%M%S')); os.makedirs(d)
    stock, new, img = [os.path.join(d, x) for x in ('vendor-stock.img', 'vendor-819.img', 'build.part.img')]
    if root(f'[ -e /vendor{MARKER} ] && echo yes; true') == 'yes':
        old, om = saved_stock(node); shutil.copyfile(old, stock); h, base, bsize = om['stock_sha'], om['new_sha'], om['new_size']
        if sha(stock) != h: die('could not copy the stock backup.')
        say('819 is already on the phone: building from the verified stock backup of ' + os.path.basename(os.path.dirname(old)))
    else:
        say('backing up /vendor from the phone')
        with open(stock, 'wb') as f: subprocess.run([ADB, 'exec-out', f"su -c 'cat {node}'"], stdin=subprocess.DEVNULL, stdout=f, check=True)
        h = sha(stock); base, bsize = h, os.path.getsize(stock)
        if h != root(f'sha256sum {node}').split()[0]: die('backup does not match the phone; check the cable and retry.')
        say('backup verified against the phone')
    if b'File not found' not in subprocess.run([tool('debugfs'), '-R', f'stat {MARKER}', stock], capture_output=True).stderr:
        shutil.rmtree(d); die('the backup is not a stock /vendor (it already contains 819).')
    shutil.copyfile(stock, img)
    info = run(tool('dumpe2fs'), '-h', img); blocks = int(re.search(r'Block count:\s+(\d+)', info)[1]); bs = int(re.search(r'Block size:\s+(\d+)', info)[1])
    os.truncate(img, blocks * bs)           # drop the old AVB footer / hash tree
    if 'shared_blocks' in info: die('this /vendor image shares blocks between files (read-only ext4) and cannot be changed safely.')
    run(tool('e2fsck'), '-fp', img, ok=(0, 1))
    os.truncate(img, blocks * bs + GROW); run(tool('resize2fs'), img)
    before = tree(stock); say(f'{len(before)} files in stock /vendor')
    abis = [x for x in ('lib64', 'lib') if f'/{x}/egl/libGLESv2_adreno.so' in before]
    if 'lib64' not in abis or '/lib64/hw/vulkan.adreno.so' not in before: die('this ROM keeps its Adreno drivers in other places; not supported.')
    tmp = tempfile.mkdtemp(prefix='v819in_'); want = {}; cmds = []
    try:
        def put(dst, data, label):
            src = os.path.join(tmp, str(len(want))); open(src, 'wb').write(data)
            want[dst] = (label, hashlib.sha256(data).hexdigest())
            if dst in before: cmds.append(f'rm {dst}')
            cmds.extend([f'write {src} {dst}', f'sif {dst} mode 0100644', f'sif {dst} uid 0', f'sif {dst} gid 0',
                         *[f'sif {dst} {t} @1230768000' for t in ('mtime', 'atime', 'ctime')], f'ea_set {dst} security.selinux {label}\\000'])
        with zipfile.ZipFile(drv) as z:
            for abi in abis:
                files = {f: z.read(f'system/vendor/{abi}/{f}') for f in COMMON}
                if abi == 'lib': files['hw/vulkan.adreno.so'] = z.read('system/vendor/lib/hw/vulkan.adreno.so')
                have = {os.path.basename(x) for x in before if x.startswith(f'/{abi}/')} | {os.path.basename(x) for x in files} | set(
                    root(f'ls /system/{abi} /system_ext/{abi} /odm/{abi} /apex/*/{abi} /apex/*/{abi}/bionic 2>/dev/null; true').split())
                miss = sorted({l for f, b in files.items() for l in needed(b)} - have)
                if miss: die(f'the 819 driver needs {abi} libraries this ROM does not have: {", ".join(miss)}')
                for f, b in files.items(): put(f'/{abi}/{f}', b, SPHAL)
            put('/lib64/hw/vulkan.adreno.so', tso, SPHAL)
        if '/etc/public.libraries.txt' in before:
            pl = [l for l in dbg(stock, 'cat /etc/public.libraries.txt').decode().splitlines() if l.strip() and 'libOpenCL' not in l]
            put('/etc/public.libraries.txt', ('\n'.join(pl + ['libOpenCL.so', 'libOpenCL_adreno.so']) + '\n').encode(), CONFIG)
        x = dbg(stock, f'cat {VKXML}').decode() if VKXML in before else ''; v = re.search(r'android\.hardware\.vulkan\.version"\s+version="(\d+)', x)
        if v and int(v[1]) < int(a.vulkan_version): put(VKXML, (x[:v.start(1)] + a.vulkan_version + x[v.end(1):]).encode(), CONFIG)
        elif not v: say('no Vulkan version file found in /vendor; the advertised version stays as it is')
        put(MARKER, f'Adreno 819.0 + Turnip (Mesa {tver}), built {time.strftime("%F %T")}\n'.encode(), CONFIG)
        say(f'writing {len(want)} files into the image')
        out = dbg_batch(img, cmds, write=True)
        bad = [l for l in out.splitlines() if not l.startswith('debugfs') and re.search(r'no space|could not|not found|error|fail|invalid|unknown|usage', l, re.I)]
        if bad: die('debugfs reported:\n' + '\n'.join(bad[:10]))
    finally: shutil.rmtree(tmp, ignore_errors=True)
    run(tool('e2fsck'), '-fyD', img, ok=(0, 1)); run(tool('e2fsck'), '-fn', img)
    say('comparing the new image with the backup, file by file')
    after = tree(img); errs = []
    for p in sorted(set(before) | set(after)):
        if p in want:
            lab, hh = want[p]; m, c = after.get(p, ((None,) * 5, None))
            if c != hh or m[:4] != ('regular', '0644', '0', '0') or len(m[4]) != 1 or lab + '\\000' not in m[4][0]: errs.append(f'wrong: {p} {m}')
        elif before.get(p) != after.get(p): errs.append(f'unexpected change: {p}')
    if errs: die('image check failed:\n' + '\n'.join(errs[:15]))
    say(f'{len(before) - sum(p in before for p in want)} stock files identical, {len(want)} driver files correct')
    os.rename(img, new)
    json.dump(dict(serial=prop('ro.serialno'), device=device(), part=part(), rom=rom_id(),
                   turnip=tver, base_sha=base, base_size=bsize, stock_sha=h, new_sha=sha(new), stock_size=os.path.getsize(stock), new_size=os.path.getsize(new)),
              open(os.path.join(d, 'build.json'), 'w'), indent=1)
    print(f'\nBUILT AND CHECKED: {new}\nNothing was changed on the phone. Keep {d} safe: it holds your backup.')

def fb(*a): return run(FB, *a)
def newest():
    b = sorted(glob.glob(os.path.join(BUILDS, '*', 'build.json')))
    if not b: die('no finished build; run "build" first.')
    return os.path.dirname(b[-1])

def confirm(word, text):
    print('\n' + text)
    try: answer = input(f'Type {word} to continue: ').strip()
    except EOFError: answer = ''
    if answer != word: die('cancelled, nothing was changed.')

def to_fastbootd(m):
    if run(ADB, 'get-state', ok=(0, 1)).strip() == 'device':
        if prop('ro.serialno') != m['serial']: die('this build belongs to a different phone.')
        run(ADB, 'reboot', 'fastboot')
    say('waiting for fastbootd')
    for _ in range(60):
        if 'fastboot' in run(FB, 'devices', ok=(0, 1)): break
        time.sleep(2)
    else: die('fastbootd did not appear. Nothing was flashed; hold power to reboot.')
    if 'is-userspace: yes' not in fb('getvar', 'is-userspace'): die('this is bootloader fastboot, not fastbootd. Nothing was flashed; run: fastboot reboot')
    p = m.get('part', 'vendor')
    if f'is-logical:{p}: yes' not in fb('getvar', f'is-logical:{p}'): die(f'{p} is not a logical partition here. Nothing was flashed; run: fastboot reboot')
    snap = re.search(r'snapshot-update-status: *(\w+)', run(FB, 'getvar', 'snapshot-update-status', ok=(0, 1)))
    if snap and snap[1] != 'none': die('a system update is still being merged. Nothing was flashed; run: fastboot reboot, wait some minutes, then retry.')
    return p

def flash(a):
    d = newest(); m = json.load(open(os.path.join(d, 'build.json'))); new, stock = os.path.join(d, 'vendor-819.img'), os.path.join(d, 'vendor-stock.img')
    say('checking image and backup'); 
    if sha(new) != m['new_sha'] or sha(stock) != m['stock_sha']: die('files in the build folder changed or are damaged; run "build" again.')
    node = phone_checks()
    if prop('ro.serialno') != m['serial']: die('this build belongs to a different phone.')
    if phone_hash(node, m.get('base_size', m['stock_size'])) != m.get('base_sha', m['stock_sha']): die('/vendor on the phone is not the one this build was made from (ROM updated or already flashed). Run "build" again.')
    if int(root('cat /sys/class/power_supply/battery/capacity')) < 40: die('charge the phone to at least 40%.')
    if prop('persist.sys.disable_rescue') != 'true': die('turn Rescue Party off first, so crashes while booting can never lead to a factory reset prompt:\n  adb shell su -c "setprop persist.sys.disable_rescue true"')
    if m.get('part', 'vendor') != part(): die('the active slot changed since this build; run "build" again.')
    mods = root(r'for d in /data/adb/modules/*; do [ -f $d/disable ] && continue; find $d -type f 2>/dev/null | grep -qE "/(libGLESv2_adreno|libEGL_adreno|libgsl|vulkan\.[a-z0-9_]+)\.so$" && basename $d; done; true').split()
    new_phone = m['device'] not in TESTED
    if new_phone: print(f'\n!!! {m["device"]} HAS NEVER BEEN TESTED. It may not boot, or the screen may stay black, until you run "restore".\n!!! Go on only if your recovery can open fastbootd without Android, and you know how to get there with the buttons.')
    confirm(m['device'] if new_phone else 'FLASH', f'Build {os.path.basename(d)} (819.0 + Turnip {m.get("turnip", "?")}): this replaces /vendor. Apps and data are not touched.\nKernelSU/Magisk GPU modules that will be disabled (not deleted): {", ".join(mods) or "none"}\nUndo at any time with: ./adreno819.py restore')
    for i in mods: root(f'touch /data/adb/modules/{i}/disable')
    root('sync'); pt = to_fastbootd(m); say(f'flashing {pt}, do not unplug'); print(fb('flash', pt, new)); fb('reboot')
    after_boot()

UNDO = 'Undo: hold power + volume up for recovery, choose "Reboot to fastboot" (fastbootd), then run: ./adreno819.py restore\nNever choose "wipe" or "factory reset"; it is not needed.'
def after_boot():
    say('waiting for Android (up to 6 minutes)'); end = time.time() + 360
    while time.time() < end:
        if run(ADB, 'get-state', ok=(0, 1)).strip() == 'device' and prop('sys.boot_completed') == '1': break
        time.sleep(3)
    else: die('Android did not finish booting.\n' + UNDO)
    say('booted; watching for crashes for 60 seconds'); time.sleep(60)
    print(root('dumpsys SurfaceFlinger | grep -E "^ *GLES:"')); print(root('cmd gpu vkjson | grep -m1 driverInfo'))
    crash = run(ADB, 'logcat', '-b', 'crash', '-d', ok=(0, 1)); names = sorted(set(re.findall(r'(?:Cmdline|Process): ([^\s,]+)', crash)))
    print('crashes since boot: ' + (', '.join(names) or 'none')); print(UNDO)

def restore(a):
    d = newest(); m = json.load(open(os.path.join(d, 'build.json'))); stock = os.path.join(d, 'vendor-stock.img')
    if sha(stock) != m['stock_sha']: die('backup is damaged!')
    if run(ADB, 'get-state', ok=(0, 1)).strip() == 'device':
        if prop('ro.serialno') != m['serial']: die('this backup belongs to a different phone.')
        if rom_id() != m['rom'] or part() != m.get('part', 'vendor'): die('the ROM or active slot changed since this backup; reflash the ROM instead.')
    confirm('RESTORE', f'Puts back the original /vendor saved in build {os.path.basename(d)} (ROM {m["rom"]}).\nDo not use it if you updated the ROM after that build.')
    pt = to_fastbootd(m); say(f'flashing original {pt}'); print(fb('flash', pt, stock)); fb('reboot')

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('command', choices=['install', 'build', 'flash', 'restore']); p.add_argument('--vulkan-version', default='4206592', help='Vulkan version number to advertise (default 1.3.0)')
    a = p.parse_args(); ADB = tool('adb', [SDK + 'adb']); FB = tool('fastboot', [SDK + 'fastboot'])
    {'install': lambda a: (build(a), flash(a)), 'build': build, 'flash': flash, 'restore': restore}[a.command](a)
