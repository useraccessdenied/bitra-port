/* Freestanding aarch64 ALSA mixer watcher (no libc, no tinyalsa on this phone): opens /dev/snd/controlC<card>, prints every control once, then polls
 * every <ms> and prints only the controls whose value changed, with a monotonic timestamp. Used to record the exact mixer sequence of a phone call on the
 * LineageOS reference system (docs/40). Read-only: only SNDRV_CTL_IOCTL_ELEM_LIST/INFO/READ.
 *   alsa-watch [card=0] [poll_ms=50] [duration_s=0 (forever)] */
#include <linux/ioctl.h>
#include <sound/asound.h>

static long sc(long n, long a, long b, long c, long d)
{
	register long x8 __asm__("x8") = n;
	register long x0 __asm__("x0") = a;
	register long x1 __asm__("x1") = b;
	register long x2 __asm__("x2") = c;
	register long x3 __asm__("x3") = d;
	__asm__ volatile("svc 0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3) : "memory");
	return x0;
}
#define SYS_openat 56
#define SYS_ioctl 29
#define SYS_write 64
#define SYS_nanosleep 101
#define SYS_clock_gettime 113
#define SYS_exit 93
#define MAXC 16384
#define VLEN 32

static char obuf[1 << 16];
static int olen;
static void flush(void) { if (olen) sc(SYS_write, 1, (long)obuf, olen, 0); olen = 0; }
static void put(const char *s) { while (*s) { if (olen >= (int)sizeof(obuf) - 2) flush(); obuf[olen++] = *s++; } }
static void putn(long v)
{
	char t[24]; int i = 0; unsigned long u;
	if (v < 0) { put("-"); u = -v; } else u = v;
	do { t[i++] = '0' + u % 10; u /= 10; } while (u);
	while (i) { char c[2] = { t[--i], 0 }; put(c); }
}
static int slen(const char *s) { int n = 0; while (s[n]) n++; return n; }

static struct snd_ctl_elem_id ids[MAXC];
static long prev[MAXC][VLEN];
static int plen[MAXC];
static struct snd_ctl_elem_info info;
static struct snd_ctl_elem_value val;

static int fd;

static long readvals(int i, long *out, int *cnt, int *type)
{
	int n, k;
	info.id = ids[i];
	if (sc(SYS_ioctl, fd, SNDRV_CTL_IOCTL_ELEM_INFO, (long)&info, 0) < 0)
		return -1;
	*type = info.type;
	n = info.count > VLEN ? VLEN : info.count;
	if (!(info.access & SNDRV_CTL_ELEM_ACCESS_READ))
		return -2;
	for (k = 0; k < (int)sizeof(val); k++) ((char *)&val)[k] = 0;
	val.id = ids[i];
	if (sc(SYS_ioctl, fd, SNDRV_CTL_IOCTL_ELEM_READ, (long)&val, 0) < 0)
		return -3;
	for (k = 0; k < n; k++) {
		switch (info.type) {
		case SNDRV_CTL_ELEM_TYPE_BOOLEAN:
		case SNDRV_CTL_ELEM_TYPE_INTEGER: out[k] = val.value.integer.value[k]; break;
		case SNDRV_CTL_ELEM_TYPE_INTEGER64: out[k] = val.value.integer64.value[k]; break;
		case SNDRV_CTL_ELEM_TYPE_ENUMERATED: out[k] = val.value.enumerated.item[k]; break;
		case SNDRV_CTL_ELEM_TYPE_BYTES: out[k] = val.value.bytes.data[k]; break;
		default: out[k] = 0;
		}
	}
	*cnt = n;
	return 0;
}

static void enum_name(int i, long item)
{
	int k;
	info.id = ids[i];
	info.value.enumerated.item = item;
	if (sc(SYS_ioctl, fd, SNDRV_CTL_IOCTL_ELEM_INFO, (long)&info, 0) == 0) {
		put(" '"); put((char *)info.value.enumerated.name); put("'");
	}
	(void)k;
}

static void show(int i, long ts, int first)
{
	int k;
	putn(ts / 1000000); put("."); { long ms = (ts / 1000) % 1000; if (ms < 100) put("0"); if (ms < 10) put("0"); putn(ms); }
	put(first ? " = " : " ~ ");
	putn(ids[i].numid); put(" "); put((char *)ids[i].name);
	if (ids[i].index) { put("#"); putn(ids[i].index); }
	put(" :");
	for (k = 0; k < plen[i]; k++) {
		put(" "); putn(prev[i][k]);
		if (info.type == SNDRV_CTL_ELEM_TYPE_ENUMERATED && k < 8) { long it = prev[i][k]; enum_name(i, it); }
		if (k >= 31) { put(" ..."); break; }
	}
	put("\n");
}

static long now_us(void)
{
	long ts[2];
	sc(SYS_clock_gettime, 1, (long)ts, 0, 0);
	return ts[0] * 1000000 + ts[1] / 1000;
}

static long atoi_(const char *s) { long v = 0; while (*s >= '0' && *s <= '9') v = v * 10 + *s++ - '0'; return v; }

void bitra_main(long *sp)
{
	char **argv = (char **)(sp + 1);
	int argc = sp[0], n, i, k, type, cnt;
	long card = argc > 1 ? atoi_(argv[1]) : 0, poll_ms = argc > 2 ? atoi_(argv[2]) : 50, dur = argc > 3 ? atoi_(argv[3]) : 0;
	char path[] = "/dev/snd/controlC0";
	struct snd_ctl_elem_list list;
	long t0, ts[2], cur[VLEN];

	path[slen(path) - 1] = '0' + card;
	fd = sc(SYS_openat, -100, (long)path, 0 /* O_RDONLY */, 0);
	if (fd < 0) { put("cannot open control device\n"); flush(); sc(SYS_exit, 1, 0, 0, 0); }
	for (k = 0; k < (int)sizeof(list); k++) ((char *)&list)[k] = 0;
	list.space = MAXC; list.pids = ids;
	if (sc(SYS_ioctl, fd, SNDRV_CTL_IOCTL_ELEM_LIST, (long)&list, 0) < 0) { put("ELEM_LIST failed\n"); flush(); sc(SYS_exit, 1, 0, 0, 0); }
	n = list.used;
	t0 = now_us();
	for (i = 0; i < n; i++) {
		if (readvals(i, cur, &cnt, &type) == 0) {
			plen[i] = cnt;
			for (k = 0; k < cnt; k++) prev[i][k] = cur[k];
			show(i, now_us() - t0, 1);
		}
	}
	put("# initial dump done, controls: "); putn(n); put("\n"); flush();
	for (;;) {
		struct { long s, ns; } req = { poll_ms / 1000, (poll_ms % 1000) * 1000000 };
		sc(SYS_nanosleep, (long)&req, 0, 0, 0);
		if (dur && now_us() - t0 > dur * 1000000) break;
		for (i = 0; i < n; i++) {
			int ch = 0;
			if (!plen[i] || readvals(i, cur, &cnt, &type) != 0) continue;
			for (k = 0; k < cnt; k++) if (cur[k] != prev[i][k]) { ch = 1; prev[i][k] = cur[k]; }
			if (ch) show(i, now_us() - t0, 0);
		}
		flush();
	}
	flush();
	sc(SYS_exit, 0, 0, 0, 0);
}

__asm__(".global _start\n_start:\n\tmov x0, sp\n\tbl bitra_main\n");
