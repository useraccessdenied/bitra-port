#!/usr/bin/env python3
"""Sahara image server for the flashless SDX55M modem (docs/39). Stdlib only. Runs ON THE PHONE (root), after SBL1 has been loaded through BHI.

  python3 modem-sahara.py [--dev /dev/wwan0firehose] [--images /lib/firmware/qcom/sdx55m] [--listen-only] [--log FILE]
  python3 modem-sahara.py --selftest

The kernel exposes the modem's SAHARA MHI channels (2/3) as a WWAN "firehose" port (drivers/net/wwan/mhi_wwan_ctrl.c, channel SAHARA). SBL1 speaks Sahara
v2/v3 on it: HELLO -> we answer HELLO_RESP (image-transfer-pending mode), then it asks for images with READ_DATA / READ_DATA64 by image id, we send the
bytes, it ends each with END_TRANSFER, and we finish with DONE. Image ids for the SDX55M come from the stock libmdmimgload.so (id:path table).
Safety: only reads the image files; never touches a partition. --listen-only prints the device's first packets and sends nothing.
"""
import argparse, glob, os, struct, sys, time

HELLO, HELLO_RESP, READ_DATA, END_TRANSFER, DONE, DONE_RESP, RESET, RESET_RESP, MEM_DEBUG, MEM_READ, CMD_READY, SWITCH_MODE, EXECUTE, EXECUTE_RESP, EXECUTE_DATA = range(1, 16)
READ_DATA64 = 0x12
MEM_DEBUG64, MEM_READ64 = 0x10, 0x11
NAMES = {1: "HELLO", 2: "HELLO_RESP", 3: "READ_DATA", 4: "END_TRANSFER", 5: "DONE", 6: "DONE_RESP", 7: "RESET", 8: "RESET_RESP", 9: "MEMORY_DEBUG",
         10: "MEMORY_READ", 11: "CMD_READY", 12: "SWITCH_MODE", 13: "EXECUTE", 14: "EXECUTE_RESP", 15: "EXECUTE_DATA", 0x10: "MEMORY_DEBUG64", 0x11: "MEMORY_READ64", 0x12: "READ_DATA64"}
# image id -> candidate file names in image/sdx55m (stock libmdmimgload.so table "id:path"; ids 16/17/20 are the efs placeholders of the stock ks example)
IMAGES = {6: ["apps.mbn"], 34: ["mdmddr.mbn"], 8: ["qdsp6sw.mbn"], 16: ["efs1.bin"], 17: ["efs2.bin"], 20: ["efs3.bin"], 21: ["sbl1.mbn"], 23: ["aop.mbn"], 25: ["tz.mbn"],
          29: ["acdb.mbn"], 33: ["hyp.mbn"], 36: ["multi_image_qti.mbn"], 37: ["multi_image.mbn"], 38: ["xbl_config.elf", "xbl_cfg.elf"],
          40: ["apdp.mbn"], 41: ["devcfg.mbn"], 42: ["sec.elf"]}
CHUNK = 0x8000       # the WWAN port's MTU


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class Sahara:
    def __init__(self, fd, images, listen_only=False, sync_dir=None, prefix="", loop=False, efs=False):
        self.fd, self.dir, self.listen_only = fd, images, listen_only
        self.sync_dir, self.prefix, self.loop, self.efs = sync_dir, prefix, loop, efs
        self.files, self.sent = {}, {}

    def find(self, iid):
        for n in IMAGES.get(iid, []):
            p = os.path.join(self.dir, n)
            if os.path.exists(p):
                return p
        return None

    def mem_read(self, addr, length, wide):
        """Sahara MEMORY_READ: ask the device for `length` bytes at `addr`, collect the raw reply."""
        if wide:
            self.send(struct.pack("<IIQQ", MEM_READ64, 24, addr, length))
        else:
            self.send(struct.pack("<IIII", MEM_READ, 16, addr, length))
        buf = b""
        while len(buf) < length:
            chunk = os.read(self.fd, 0x10000)
            if not chunk:
                break
            buf += chunk
        return buf

    def memdebug(self, addr, length, wide):
        """The device offers a memory table (EFS sync / DDR training data): read the table, then every region, and save each region as a file named by the
        device under sync_dir (prefix + sanitised name). Files only, never a partition."""
        tbl = self.mem_read(addr, length, wide)
        esz = 64 if wide else 52
        fmt = "<QQQ20s20s" if wide else "<III20s20s"
        for i in range(len(tbl) // esz):
            pref, base, ln, desc, name = struct.unpack_from(fmt, tbl, i * esz)
            desc, name = desc.split(b"\0")[0].decode("latin1"), name.split(b"\0")[0].decode("latin1")
            log(f"MEMORY table[{i}] save_pref {pref} base {base:#x} length {ln} desc '{desc}' file '{name}'")
            if not ln or not name or not self.sync_dir:
                continue
            data = b""
            while len(data) < ln:
                data += self.mem_read(base + len(data), min(ln - len(data), 0x100000), wide)
                if not data:
                    break
            fn = os.path.basename(name.replace("/", "_")) or "unnamed"
            os.makedirs(self.sync_dir, exist_ok=True)
            tmp = os.path.join(self.sync_dir, self.prefix + fn + ".part")
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, os.path.join(self.sync_dir, self.prefix + fn))
            log(f"saved {len(data)} bytes to {os.path.join(self.sync_dir, self.prefix + fn)}")
        self.send(struct.pack("<II", RESET, 8))

    def send(self, data):
        os.write(self.fd, data)

    def run(self):
        while True:
            try:
                pkt = os.read(self.fd, 0x10000)
            except OSError as e:
                log("channel gone:", e); return 0
            if not pkt:
                log("device closed the channel"); return 0
            cmd, ln = struct.unpack_from("<II", pkt)
            log("<-", NAMES.get(cmd, hex(cmd)), "len", ln, "payload", pkt[8:ln].hex())
            if self.listen_only:
                if cmd == HELLO:
                    log("listen-only: not answering"); return 0
                continue
            if cmd == HELLO:
                ver, compat, maxcmd, mode = struct.unpack_from("<IIII", pkt, 8)
                log(f"HELLO version {ver} compat {compat} max command packet {maxcmd} mode {mode}")
                self.send(struct.pack("<IIIIIIIIIIII", HELLO_RESP, 0x30, ver, compat, 0, mode if self.efs else 0, 0, 0, 0, 0, 0, 0))
            elif cmd in (READ_DATA, READ_DATA64):
                if cmd == READ_DATA:
                    iid, off, length = struct.unpack_from("<III", pkt, 8)
                else:
                    iid, off, length = struct.unpack_from("<QQQ", pkt, 8)
                path = self.find(iid)
                log(f"READ_DATA image {iid} ({'/'.join(IMAGES.get(iid, ['UNKNOWN']))}) offset {off} length {length} -> {path}")
                if not path:
                    log("no file for this image id: stopping (add it to IMAGES)"); return 2
                with open(path, "rb") as f:
                    f.seek(off); data = f.read(length)
                if len(data) < length:
                    data += b"\0" * (length - len(data)); log("note: request beyond the end of the file, zero padded")
                for i in range(0, len(data), CHUNK):
                    self.send(data[i:i + CHUNK])
                self.sent[iid] = self.sent.get(iid, 0) + length
            elif cmd == END_TRANSFER:
                iid, status = struct.unpack_from("<II", pkt, 8)
                log(f"END_TRANSFER image {iid} status {status}")
                if status != 0:
                    log("device reports a transfer error: stopping"); return 3
                self.send(struct.pack("<II", DONE, 8))
            elif cmd == DONE_RESP:
                st = struct.unpack_from("<I", pkt, 8)[0] if ln >= 12 else -1
                log(f"DONE_RESP image_tx_status {st} ({'complete' if st == 1 else 'pending: next image/stage'})")
                if st == 1:
                    log("all images transferred:", self.sent); return 0
            elif cmd == MEM_DEBUG:
                self.memdebug(*struct.unpack_from("<II", pkt, 8), False)
            elif cmd == MEM_DEBUG64:
                self.memdebug(*struct.unpack_from("<QQ", pkt, 8), True)
            elif cmd == CMD_READY:
                log("CMD_READY: switching the modem back to image-transfer mode")
                self.send(struct.pack("<III", SWITCH_MODE, 12, 0))
            elif cmd == RESET_RESP:
                log("RESET_RESP")
                if not self.loop:
                    return 0
            else:
                log("unhandled command, ignoring")


def selftest():
    """A fake modem on a socketpair: HELLO, READ_DATA for two images (one 64-bit), END_TRANSFER, DONE, DONE_RESP."""
    import socket, tempfile, threading
    d = tempfile.mkdtemp()
    open(os.path.join(d, "sbl1.mbn"), "wb").write(bytes(range(256)) * 20)
    open(os.path.join(d, "tz.mbn"), "wb").write(b"T" * 100)
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    res = {}

    def modem():
        b.send(struct.pack("<IIIIII", HELLO, 0x30, 2, 1, 0x400, 0) + b"\0" * 24)
        r = b.recv(0x1000); assert struct.unpack_from("<II", r) == (HELLO_RESP, 0x30), r
        b.send(struct.pack("<IIIII", READ_DATA, 20, 21, 16, 64)); got = b.recv(0x10000); assert got == (bytes(range(256)) * 20)[16:80], got
        b.send(struct.pack("<IIIQQ", READ_DATA, 20, 21, 0, 0)[:0] + struct.pack("<IIQQQ", READ_DATA64, 32, 25, 90, 20))
        got = b.recv(0x10000); assert got == b"T" * 10 + b"\0" * 10, got
        b.send(struct.pack("<IIII", END_TRANSFER, 16, 21, 0)); r = b.recv(0x100); assert r == struct.pack("<II", DONE, 8), r
        b.send(struct.pack("<III", DONE_RESP, 12, 1)); res["ok"] = True
    t = threading.Thread(target=modem); t.start()
    rc = Sahara(a.fileno(), d).run(); t.join()
    assert res.get("ok") and rc == 0, (res, rc)
    log("selftest passed")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dev"); ap.add_argument("--images", default="/lib/firmware/qcom/sdx55m")
    ap.add_argument("--sync-dir", default="/var/lib/bitra-modem/sync"); ap.add_argument("--prefix", default="mdm1")
    ap.add_argument("--efs", action="store_true", help="EFS sync channel (mission mode): echo the device mode, loop forever")
    ap.add_argument("--listen-only", action="store_true"); ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    dev = a.dev or (sorted(glob.glob("/dev/wwan*firehose*")) or [None])[0]
    if not dev:
        sys.exit("no /dev/wwan*firehose* port (is mhi_wwan_ctrl loaded and the modem in SBL?)")
    fd = os.open(dev, os.O_RDWR)
    log("serving", a.images, "on", dev, "(listen-only)" if a.listen_only else "")
    sys.exit(Sahara(fd, a.images, a.listen_only, a.sync_dir, a.prefix, a.efs, a.efs).run())


main()
