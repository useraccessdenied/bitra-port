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
    s = socket.socket(AF_QIPCRTR, socket.SOCK_DGRAM)
    s.bind((1, 0))
    node, port = s.getsockname()[:2]
    print(time.strftime("%H:%M:%S"), f"bound node {node} port {port}", flush=True)
    s.sendto(struct.pack("<IIIII", NEW_SERVER, 14, 1, node, port), (node, CTRL_PORT))      # RMTFS service
    s.sendto(struct.pack("<IIIII", NEW_LOOKUP, 0, 0, 0, 0), (node, CTRL_PORT))            # list every service
    t0 = time.time()
    while time.time() - t0 < secs:
        r, _, _ = select.select([s], [], [], 1)
        if not r:
            continue
        data, addr = s.recvfrom(65536)
        ts = time.strftime("%H:%M:%S")
        if addr[1] == CTRL_PORT and len(data) >= 4:
            cmd = struct.unpack_from("<I", data)[0]
            if cmd in (NEW_SERVER, DEL_SERVER) and len(data) >= 20:
                _, svc, inst, n, p = struct.unpack_from("<IIIII", data)
                print(ts, "NS", "NEW" if cmd == NEW_SERVER else "DEL", f"service {svc} instance {inst:#x} node {n} port {p}", flush=True)
            else:
                print(ts, "NS ctrl", data.hex(), flush=True)
        elif len(data) >= 7:
            ctl, txn, msg, ln = struct.unpack_from("<BHHH", data)
            print(ts, f"from {addr}: QMI ctl {ctl:#x} txn {txn} msg {msg:#x} len {ln} tlvs {tlvs(data[7:7 + ln])}", flush=True)
        else:
            print(ts, f"from {addr}: {data.hex()}", flush=True)
    print("probe end")


main()
