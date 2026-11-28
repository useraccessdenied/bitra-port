#!/usr/bin/env python3
"""TFTP-over-QRTR server for the flashless SDX55M modem (docs/39 phase 3). Stdlib only, run as root ON THE PHONE, started BEFORE the modem boots.

The stock `tftp_server` (vendor.qti.tftp.rc) registers QRTR service 4096 once per subsystem, with the RAW instance numbers 1..12
(1 msm/mpss, 2 msm/adsp, 3 mdm/mpss, ...). The external SDX55M's MPSS is instance 3 and talks to it ~0.6 s after mission mode:
WRQ /readwrite/server_check.txt, RRQs for /readonly/firmware/image/modem_pr/... (MCFG configs) and /readwrite/... (cache files).
Alpine's tqftpserv only registers instance 1 (the SoC modem), so the modem never found a server.
Wire format (copied from the stock strace): TFTP (RFC 1350) with options blksize, timeoutms, tsize, seek, rsize, wsize, append, unlink; every transfer is
served from a NEW socket connected to the requester; the OACK echoes the options; errors are `\\0\\5\\0\\1Err=2 String=No such file or directory`.
Paths: /readonly/firmware/image/X -> RO_ROOT/X, /readwrite/X -> RW_ROOT/X (parents created on write). No other path is reachable.
  modem-tftp.py [--ro /var/lib/bitra-modem/fw] [--rw /var/lib/bitra-modem/rfs/mdm/mpss] [--instance 3] [--seconds N]
  modem-tftp.py --selftest
"""
import argparse, os, socket, struct, sys, threading, time

AF_QIPCRTR = 42
CTRL_PORT = 0xfffffffe
NEW_SERVER = 4
RRQ, WRQ, DATA, ACK, ERROR, OACK = 1, 2, 3, 4, 5, 6


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def parse_req(b):
    parts = b[2:].split(b"\0")
    name, mode = parts[0].decode("latin1"), parts[1].decode("latin1") if len(parts) > 1 else "octet"
    opts, rest = {}, parts[2:]
    for i in range(0, len(rest) - 1, 2):
        opts[rest[i].decode("latin1").lower()] = rest[i + 1].decode("latin1")
    return name, mode, opts


def oack(opts):
    return struct.pack(">H", OACK) + b"".join(k.encode() + b"\0" + str(v).encode() + b"\0" for k, v in opts.items())


def err(code, msg):
    return struct.pack(">HH", ERROR, code) + msg.encode() + b"\0"


class Server:
    def __init__(self, ro, rw, mk_sock):
        self.ro, self.rw, self.mk_sock = ro, rw, mk_sock

    def resolve(self, name):
        for pre, root in (("/readonly/firmware/image/", self.ro), ("/readwrite/", self.rw)):
            if name.startswith(pre):
                rel = os.path.normpath(name[len(pre):])
                if rel.startswith("..") or os.path.isabs(rel):
                    return None, pre
                return os.path.join(root, rel), pre
        return None, None

    def handle(self, pkt, addr):
        op = struct.unpack(">H", pkt[:2])[0]
        name, mode, opts = parse_req(pkt)
        path, pre = self.resolve(name)
        s = self.mk_sock(addr)
        s.settimeout(5)
        try:
            log(f"{'RRQ' if op == RRQ else 'WRQ'} {name} {opts} from {addr}")
            if path is None:
                s.send(err(2, "Access violation")); return
            blk = min(int(opts.get("blksize", 512)), 7680 * 4)
            wsz = max(1, int(opts.get("wsize", 1)))
            if op == RRQ:
                self.read(s, path, opts, blk, wsz)
            elif pre == "/readwrite/":
                self.write(s, path, opts, blk, wsz)
            else:
                s.send(err(2, "Access violation"))
        except (OSError, socket.timeout) as e:
            log("transfer error:", name, e)
        finally:
            s.close()

    def read(self, s, path, opts, blk, wsz):
        try:
            size = os.path.getsize(path)
            f = open(path, "rb")
        except OSError:
            s.send(err(1, "Err=2 String=No such file or directory")); log("  -> not found"); return
        with f:
            seek = int(opts.get("seek", 0))
            want = int(opts["rsize"]) if "rsize" in opts and int(opts["rsize"]) > 0 else None
            reply = {k: v for k, v in opts.items() if k not in ("tsize",)}
            if "tsize" in opts:
                reply["tsize"] = size
            if "blksize" in reply:
                reply["blksize"] = blk
            if reply:
                s.send(oack(reply))
                try:
                    a = s.recv(65536)
                except socket.timeout:
                    return
                if len(a) >= 2 and struct.unpack(">H", a[:2])[0] == ERROR:
                    log("  client ended after OACK:", a[4:].rstrip(b"\0")); return
            f.seek(seek)
            left = want if want is not None else size - seek
            n, done = 1, False
            while not done:
                start = n
                for _ in range(wsz):
                    chunk = f.read(min(blk, max(left, 0)))
                    left -= len(chunk)
                    s.send(struct.pack(">HH", DATA, n & 0xffff) + chunk)
                    n += 1
                    if len(chunk) < blk:
                        done = True; break
                a = s.recv(65536)
                if len(a) >= 4 and struct.unpack(">H", a[:2])[0] == ERROR:
                    log("  client ended:", a[4:].rstrip(b"\0")); return
            log(f"  sent {os.path.basename(path)} ({n - 1} blocks)")

    def write(self, s, path, opts, blk, wsz):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if "unlink" in opts:
            try: os.unlink(path)
            except OSError: pass
        mode = "ab" if "append" in opts else "wb"
        reply = {k: v for k, v in opts.items() if k in ("blksize", "timeoutms", "wsize", "append", "unlink")}
        if "blksize" in reply:
            reply["blksize"] = blk
        with open(path, mode) as f:
            s.send(oack(reply) if reply else struct.pack(">HH", ACK, 0))
            n = 1
            while True:
                p = s.recv(65536)
                oc = struct.unpack(">H", p[:2])[0]
                if oc == ERROR:
                    log("  client ended:", p[4:].rstrip(b"\0")); return
                if oc != DATA:
                    continue
                num = struct.unpack(">H", p[2:4])[0]
                if num == (n & 0xffff):
                    f.write(p[4:]); n += 1
                last = len(p) - 4 < blk
                if last or (num % wsz == 0):
                    s.send(struct.pack(">HH", ACK, num))
                if last and num == ((n - 1) & 0xffff):
                    break
            f.flush()
        log(f"  wrote {path} ({n - 1} blocks)")


def serve_qrtr(a):
    srv = Server(a.ro, a.rw, lambda addr: _connected(addr))
    socks = []
    for inst in a.instance:
        s = socket.socket(AF_QIPCRTR, socket.SOCK_DGRAM)
        s.bind((1, 0))
        node, port = s.getsockname()[:2]
        s.sendto(struct.pack("<IIIII", NEW_SERVER, 4096, inst, node, port), (node, CTRL_PORT))
        socks.append(s); log(f"registered service 4096 instance {inst} at {node}:{port}")
    t0 = time.time()
    import select
    while a.seconds == 0 or time.time() - t0 < a.seconds:
        r, _, _ = select.select(socks, [], [], 1)
        for s in r:
            data, addr = s.recvfrom(65536)
            if len(data) >= 2 and struct.unpack(">H", data[:2])[0] in (RRQ, WRQ):
                threading.Thread(target=srv.handle, args=(data, addr[:2]), daemon=True).start()


def _connected(addr):
    c = socket.socket(AF_QIPCRTR, socket.SOCK_DGRAM)
    c.connect(addr)
    return c


def selftest():
    """UDP loopback stand-in for QRTR: RRQ with options (multi-block, windowed), RRQ not found, WRQ then read back."""
    import tempfile
    ro, rw = tempfile.mkdtemp(), tempfile.mkdtemp()
    os.makedirs(os.path.join(ro, "modem_pr")); data = os.urandom(20000)
    open(os.path.join(ro, "modem_pr", "x.mbn"), "wb").write(data)
    box = {}
    def mk(addr):
        c = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); c.connect(addr); return c
    srv = Server(ro, rw, mk)
    ls = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); ls.bind(("127.0.0.1", 0))
    def loop():
        while True:
            d, ad = ls.recvfrom(65536)
            if d == b"quit": return
            threading.Thread(target=srv.handle, args=(d, ad), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
    def cl():
        c = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); c.settimeout(3); return c
    def req(op, name, opts):
        return struct.pack(">H", op) + name.encode() + b"\0octet\0" + b"".join(k.encode() + b"\0" + v.encode() + b"\0" for k, v in opts.items())
    # 1. read, windowed, blksize 4096, wsize 2
    c = cl(); c.sendto(req(RRQ, "/readonly/firmware/image/modem_pr/x.mbn", {"blksize": "4096", "timeoutms": "1000", "tsize": "0", "wsize": "2"}), ls.getsockname())
    p, srv_addr = c.recvfrom(65536); assert p[:2] == b"\0\6" and b"tsize\0" + b"20000\0" in p, p
    c.sendto(b"\0\4\0\0", srv_addr); got, n = b"", 0
    while True:
        p, _ = c.recvfrom(65536); assert p[:2] == b"\0\3"; got += p[4:]; n += 1
        last = len(p) - 4 < 4096
        if last or n % 2 == 0: c.sendto(b"\0\4" + p[2:4], srv_addr)
        if last: break
    assert got == data, (len(got), len(data))
    # 2. not found
    c = cl(); c.sendto(req(RRQ, "/readonly/firmware/image/modem_pr/none", {"blksize": "512"}), ls.getsockname())
    p, _ = c.recvfrom(65536); assert p[:4] == b"\0\5\0\1", p
    # 3. write 3 blocks then read back with seek/rsize
    c = cl(); c.sendto(req(WRQ, "/readwrite/a/b.bin", {"blksize": "1000", "wsize": "10"}), ls.getsockname())
    p, srv_addr = c.recvfrom(65536); assert p[:2] == b"\0\6", p
    payload = os.urandom(2500)
    for i, off in enumerate(range(0, 2500, 1000), 1):
        c.sendto(struct.pack(">HH", 3, i) + payload[off:off + 1000], srv_addr)
    p, _ = c.recvfrom(65536); assert p == b"\0\4\0\3", p
    time.sleep(0.2); assert open(os.path.join(rw, "a", "b.bin"), "rb").read() == payload
    c = cl(); c.sendto(req(RRQ, "/readwrite/a/b.bin", {"blksize": "1000", "seek": "1000", "rsize": "1200", "wsize": "10"}), ls.getsockname())
    p, srv_addr = c.recvfrom(65536); c.sendto(b"\0\4\0\0", srv_addr)
    out = b""
    while True:
        p, _ = c.recvfrom(65536); out += p[4:]
        if len(p) - 4 < 1000: c.sendto(b"\0\4" + p[2:4], srv_addr); break
    assert out == payload[1000:2200], len(out)
    # 4. traversal refused
    c = cl(); c.sendto(req(RRQ, "/readwrite/../etc/passwd", {}), ls.getsockname()); p, _ = c.recvfrom(65536); assert p[:2] == b"\0\5", p
    ls.sendto(b"quit", ls.getsockname()); log("selftest passed")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ro", default="/var/lib/bitra-modem/fw"); ap.add_argument("--rw", default="/var/lib/bitra-modem/rfs/mdm/mpss")
    ap.add_argument("--instance", type=int, nargs="+", default=[3]); ap.add_argument("--seconds", type=int, default=0)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    os.makedirs(a.rw, exist_ok=True)
    serve_qrtr(a)


main()
