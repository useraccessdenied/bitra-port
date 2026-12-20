#!/usr/bin/env python3
"""hakios-repack-adreno.py EFI_DIR N OUT.img [--hakios DIR]

Make an image from an already built OpenCore EFI tree with a different `adreno=N` boot-arg, without
rebuilding the kernel or the loader: copy the tree, change every `adreno=<digits>` in OC/config.plist
(it appears in two places), and pack it with uefi/hakios-bitra/mkbitra_gz.py.

Any other boot-arg can be changed the same way with --arg NAME (the value is then N), e.g. for experiments
that only need a different boot-arg:  hakios-repack-adreno.py out-gpu19/EFI 3 x.img --arg adreno_core_match

The packer embeds something that changes on every run: two images of the same tree have different sha256
(about 85000 bytes differ in the compressed stream), so always sha256 the result and stage it with
`bitra-agent stage --sha256`.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PACKER = os.path.join(HERE, '..', 'uefi', 'hakios-bitra', 'mkbitra_gz.py')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('efi_dir')
    ap.add_argument('value')
    ap.add_argument('out')
    ap.add_argument('--hakios', default=os.path.join(HERE, '..', '..', 'hakios', 'main'),
                    help='the HakiOS tree the packer is given (default ../../hakios/main)')
    ap.add_argument('--arg', default='adreno', help='the boot-arg to change (default adreno)')
    a = ap.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_]+', a.arg) or not re.fullmatch(r'[0-9A-Za-z_.,x]+', a.value):
        sys.exit('refusing odd boot-arg name or value')
    out = os.path.abspath(a.out)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(out)) as tmp:
        efi = os.path.join(tmp, 'EFI')
        shutil.copytree(a.efi_dir, efi)
        plist = os.path.join(efi, 'OC', 'config.plist')
        with open(plist, encoding='utf-8') as f:
            text = f.read()
        pat = r'\b%s=[0-9A-Za-z_.,x]+' % re.escape(a.arg)
        new, count = re.subn(pat, '%s=%s' % (a.arg, a.value), text)
        if count == 0:
            sys.exit('no %s= in %s: nothing to change' % (a.arg, plist))
        with open(plist, 'w', encoding='utf-8') as f:
            f.write(new)
        r = subprocess.run([sys.executable, PACKER, os.path.abspath(a.hakios), efi, '-o', out],
                           capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit('packer failed:\n' + r.stdout + r.stderr)
        print(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else 'packed')
        print('%s=%s replaced %d time(s)' % (a.arg, a.value, count))
    sha = subprocess.run(['sha256sum', out], capture_output=True, text=True).stdout.split()[0]
    print('sha256', sha)


if __name__ == '__main__':
    main()
