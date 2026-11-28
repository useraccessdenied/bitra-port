#!/usr/bin/env python3
"""Phone-side QRTR probe for the SDX55M modem (docs/39 phase 3). Stdlib only, run as root.
Registers the remote-storage service (14, version 1) with the in-kernel QRTR name server, then logs every packet that reaches it (QMI header and TLVs
decoded) and every other service the name server announces. Replies to nothing by default: it only shows what the modem asks for.
  modem-rmtfs-probe.py [--seconds N] [--lookup]
Safety: no partition or flash access at all."""
import socket, struct, sys, time, select

AF_QIPCRTR = 42
CTRL_PORT = 0xfffffffe
NEW_SERVER, DEL_SERVER, HELLO, NEW_LOOKUP = 4, 5, 2, 0x10


def tlvs(b):
    out = []
    i = 0
    while i + 3 <= len(b):
        t, ln = b[i], struct.unpack_from("<H", b, i + 1)[0]
        out.append((t, b[i + 3:i + 3 + ln].hex() if ln > 32 else b[i + 3:i + 3 + ln]))
        i += 3 + ln
    return out


def main():
    secs = int(sys.argv[sys.argv.index("--seconds") + 1]) if "--seconds" in sys.argv else 120
    socks, inst_of = [], {}
    s = socket.socket(AF_QIPCRTR, socket.SOCK_DGRAM)
    s.bind((1, 0))
    node, port = s.getsockname()[:2]
    print(time.strftime("%H:%M:%S"), f"bound node {node} port {port}", flush=True)
    s.sendto(struct.pack("<IIIII", NEW_SERVER, 14, 1, node, port), (node, CTRL_PORT))      # RMTFS service
    if "--tftp" in sys.argv:       # TFTP service 4096, one instance per subsystem like the stock tftp_server (3 = mdm/mpss); version 1
        for inst in range(0, 13):       # a socket can register one instance of a service: one socket per instance
            t = socket.socket(AF_QIPCRTR, socket.SOCK_DGRAM)
            t.bind((1, 0))
            tn, tp = t.getsockname()[:2]
            t.sendto(struct.pack("<IIIII", NEW_SERVER, 4096, 1 | (inst << 8), tn, tp), (tn, CTRL_PORT))
            socks.append(t); inst_of[t] = inst
    s.sendto(struct.pack("<IIIII", NEW_LOOKUP, 0, 0, 0, 0), (node, CTRL_PORT))            # list every service
    t0 = time.time()
    allsocks = [s] + socks
    while time.time() - t0 < secs:
        r, _, _ = select.select(allsocks, [], [], 1)
        if not r:
            continue
        src = r[0]
        data, addr = src.recvfrom(65536)
        ts = time.strftime("%H:%M:%S")
        if addr[1] == CTRL_PORT and len(data) >= 4:
            cmd = struct.unpack_from("<I", data)[0]
            if cmd in (NEW_SERVER, DEL_SERVER) and len(data) >= 20:
                _, svc, inst, n, p = struct.unpack_from("<IIIII", data)
                print(ts, "NS", "NEW" if cmd == NEW_SERVER else "DEL", f"service {svc} instance {inst:#x} node {n} port {p}", flush=True)
            else:
                print(ts, "NS ctrl", data.hex(), flush=True)
        elif "--tftp" in sys.argv and len(data) >= 2 and 1 <= struct.unpack(">H", data[:2])[0] <= 6:
            op = struct.unpack(">H", data[:2])[0]
            print(ts, f"TFTP instance {inst_of.get(src)} from {addr} op {op}", data[2:].split(b"\0")[:12], flush=True)
        elif len(data) >= 7:
            ctl, txn, msg, ln = struct.unpack_from("<BHHH", data)
            print(ts, f"from {addr}: QMI ctl {ctl:#x} txn {txn} msg {msg:#x} len {ln} tlvs {tlvs(data[7:7 + ln])}", flush=True)
        else:
            print(ts, f"from {addr}: {data.hex()}", flush=True)
    print("probe end")


main()
