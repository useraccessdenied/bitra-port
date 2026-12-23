/* Freestanding aarch64 reboot(2) with an argument: rebootarg bootloader|recovery|"" (no libc). */
static long sc4(long n, long a, long b, long c, long d) {
	register long x8 __asm__("x8") = n, x0 __asm__("x0") = a, x1 __asm__("x1") = b, x2 __asm__("x2") = c, x3 __asm__("x3") = d;
	__asm__ volatile("svc 0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3) : "memory");
	return x0;
}
void c_main(long *sp) {
	long argc = sp[0];
	const char *arg = argc > 1 ? (const char *)sp[2] : "";
	sc4(81, 0, 0, 0, 0);                                 /* sync */
	sc4(142, 0xfee1dead, 672274793, 0xA1B2C3D4, (long)arg);   /* LINUX_REBOOT_CMD_RESTART2 */
	for (;;) ;
}
__asm__(".globl _start\n_start:\n mov x0, sp\n bl c_main\n");
