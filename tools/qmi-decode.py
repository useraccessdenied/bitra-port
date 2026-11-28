#!/usr/bin/env python3
"""Decode QMI-over-QRTR messages from strace -x output. Usage: qmidec.py FILE... [--raw]"""
import re, sys, struct

SVC = {0: 'CTL', 1: 'WDS', 2: 'DMS', 3: 'NAS', 4: 'QOS', 5: 'WMS', 9: 'VOICE', 0xb: 'UIM', 0xc: 'PBM',
       0x10: 'LOC', 0x11: 'SAR', 0x12: 'IMSS', 0x1a: 'WDA', 0x1e: 'QCMAP', 0x22: 'COEX', 0x24: 'PDC',
       0x2a: 'DSD', 0x2b: 'RFRPE', 0x2f: 'IMSA', 0x30: 'DFS', 0x31: 'IPA', 0x33: 'CSVT', 0x34: 'QMI_ATS?',
       0x38: '0x38', 0x39: '0x39', 0x3a: '0x3a', 0x45: '0x45', 0x4f: '0x4f', 0x4d: 'DSD?', 0x50: 'DPM?'}

LINE = re.compile(r'^(\d+)\s+(\d\d:\d\d:\d\d\.\d+)\s+(.*)$')
STR = re.compile(r'"((?:[^"\\]|\\.)*)"')
SA = re.compile(r'sa_family=AF_QIPCRTR, sa_data="((?:[^"\\]|\\.)*)"')


def unesc(s):
    out = bytearray(); i = 0
    while i < len(s):
        c = s[i]
        if c == '\\':
            n = s[i + 1]
            if n == 'x':
                out.append(int(s[i + 2:i + 4], 16)); i += 4; continue
            m = {'n': 10, 't': 9, 'r': 13, 'v': 11, 'f': 12, '\\': 92, '"': 34, '0': 0}
            out.append(m.get(n, ord(n))); i += 2; continue
        out.append(ord(c)); i += 1
    return bytes(out)


def tlvs(b):
    r = []; i = 0
    while i + 3 <= len(b):
        t = b[i]; l = struct.unpack_from('<H', b, i + 1)[0]
        r.append((t, b[i + 3:i + 3 + l])); i += 3 + l
    return r


def main():
    files = [a for a in sys.argv[1:] if not a.startswith('--')]
    ev = []
    for fn in files:
        tag = fn.split('/')[-1].replace('st_', '').replace('.txt', '')
        pend = {}
        fdsvc = {}
        portsvc = {}
        qfds = set()
        for line in open(fn, errors='replace'):
            m = LINE.match(line.rstrip('\n'))
            if not m:
                continue
            pid, ts, rest = m.groups()
            mm = re.match(r'(sendto|recvfrom|sendmsg|recvmsg)\((\d+), (.*)', rest)
            if mm:
                sc, fd, tail = mm.group(1), int(mm.group(2)), mm.group(3)
                if '<unfinished' in tail and sc.startswith('recv'):
                    pend[pid] = (sc, fd); continue
            else:
                mm = re.match(r'<\.\.\. (sendto|recvfrom|sendmsg|recvmsg) resumed>(.*)', rest)
                if not mm:
                    continue
                sc = mm.group(1)
                if sc.startswith('send') or pid not in pend:
                    continue
                fd = pend.pop(pid)[1]; tail = mm.group(2)
            if 'AF_NETLINK' in tail or sc.endswith('msg'):
                continue
            sm = STR.search(tail)
            if not sm:
                continue
            data = unesc(sm.group(1))
            sa = SA.search(tail)
            addr = None
            if sa:
                a = unesc(sa.group(1))
                if len(a) >= 10:
                    node, port = struct.unpack_from('<II', a, 2)
                    addr = (node, port)
            ret = re.search(r'= (-?\d+)', tail.split('}')[-1] if '}' in tail else tail)
            if addr and addr[1] == 0xfffffffe or (addr is None and len(data) == 20 and data[0] in (4, 5, 10) and data[1:4] == b'\0\0\0'):
                cmd, svc, ins, node, port = struct.unpack_from('<5I', data, 0)
                if cmd == 10:
                    fdsvc[fd] = svc
                    ev.append((ts, tag, fd, f'CTRL LOOKUP svc {svc}({SVC.get(svc, "?")}) inst {ins:#x}'))
                elif cmd in (4, 5):
                    if svc:
                        portsvc[(node, port)] = svc
                    ev.append((ts, tag, fd, f'CTRL {"NEW" if cmd == 4 else "DEL"}_SERVER svc {svc}({SVC.get(svc, "?")}) ver {ins & 0xff} inst {ins >> 8} node {node} port {port:#x}'))
                continue
            if addr is not None:
                qfds.add((pid if False else 0, fd))
            elif (0, fd) not in qfds:
                continue
            if len(data) < 7:
                continue
            typ, txn, mid, ln = struct.unpack_from('<BHHH', data, 0)
            svc = portsvc.get(addr, fdsvc.get(fd))
            sname = SVC.get(svc, f'?{svc}') if svc is not None else f'port{addr[1]:#x}' if addr else f'fd{fd}'
            d = {0: 'REQ', 2: 'RSP', 4: 'IND'}.get(typ, f't{typ}')
            dirn = '->' if sc.startswith('send') else '<-'
            tl = tlvs(data[7:7 + ln])
            txt = ' '.join(f'{t:02x}:{v.hex()}' for t, v in tl)
            ev.append((ts, tag, fd, f'{dirn} {sname:5} port={addr[1] if addr else "?":} {d} txn={txn} msg={mid:#06x} {txt}'))
    ev.sort()
    for ts, tag, fd, s in ev:
        print(ts, f'{tag:18}', f'fd{fd:<4}', s[:900])


if __name__ == '__main__':
    main()
