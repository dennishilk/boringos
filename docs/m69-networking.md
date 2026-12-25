# M69 networking foundation

M69 adds the first native BoringOS Ethernet and Internet-facing networking path.
It deliberately starts narrow: one bounded NIC driver and the protocols required
for an interactive `ping`, without introducing TCP, sockets, a background
network daemon, or a general-purpose dynamic packet allocator.

## Security contract

Every received frame is untrusted input.

The network path therefore:

- validates Ethernet, ARP, IPv4, UDP, ICMP, DHCP and DNS lengths before field access;
- validates IPv4, ICMP and non-zero UDP checksums;
- rejects IPv4 fragments instead of attempting reassembly;
- bounds the ARP cache, DHCP option walk, DNS record count and DNS compression depth;
- rejects malformed or looping DNS compression pointers;
- never allocates memory according to an untrusted packet length;
- drops unknown or malformed input without changing protocol state;
- accepts ICMP replies only for the expected peer, identifier and sequence;
- validates DHCP transaction identity and client MAC before accepting an offer/ACK;
- validates DNS transaction ID, response/opcode/rcode state and the expected DNS
  server path before accepting an A record.

This is a correctness boundary, not a claim that ARP, DHCP or DNS are
cryptographically authenticated. Those protocols are inherently spoofable on an
untrusted local network.

## Driver boundary

The first hardware driver is the classic Intel E1000 family used by the BoringOS
QEMU reference path. The driver uses bounded legacy RX/TX descriptor rings,
PMM-owned DMA memory below 4 GiB and polling rather than interrupts.

The physical Cthulhu Ethernet PCI identity was not recorded before M69. M69
therefore does not claim physical NIC support yet. If a physical `ping` sees an
Ethernet controller outside the supported set, the shell reports its PCI
vendor/device ID and BDF so the next driver can be added without reopening the
protocol stack.

## Protocol path

The initial command path is:

```text
boring-shell
  -> NET_PING syscall
  -> E1000
  -> DHCP
  -> ARP
  -> IPv4
  -> ICMP
```

For hostnames it extends to:

```text
DHCP-provided DNS server
  -> UDP
  -> bounded DNS A lookup
  -> ICMP
```

Network initialization is lazy: ordinary boot, USB, storage, display and input
do not touch the NIC. The first `ping` initializes the driver and obtains a DHCP
lease.

## Timeout clock

The x86-64 syscall entry masks IF through IA32_FMASK. A network syscall therefore
must not depend on interrupt-driven `timer_ticks()` advancing while the syscall
is active. The original October implementation switched to IRQ-driven ticks,
which never advanced during a silent response wait; its tick/millihertz
conversion also did not produce microseconds. The December 25 correction uses
a shared `timer_poll_clock` to latch PIT channel 0 without reprogramming the
established scheduler timer, enabling interrupts, or requiring IRQ0 delivery.

The mode-2 down-counter tracks oscillator counts across a reload; deadlines
are converted from milliseconds into rounded-up counts using the input clock
frequency (1,193,182 Hz), and elapsed time back into milliseconds. Receive
polling is divided into small batches so that samples are frequent relative to
one PIT period. A failed, out-of-range or stalled counter fails closed rather
than inventing an elapsed time or polling forever on an unchanged counter.
ICMP response timing starts after the bounded transmit completes.

This is the existing single-CPU PIC/PIT platform's short polling clock, not a
general SMP monotonic time service. To count reloads correctly, sample at least
once per PIT period; delayed samples (e.g. VM suspension) may undercount elapsed
time. Physical timing and later interrupt-driven networking remain to be
verified. The synchronous network syscall remains a bounded polling path,
not a background networking service.

## Acceptance

Host tests exercise IPv4 literal bounds, checksum validation and hostile DNS
name/compression cases. They also model the actual polled-clock arithmetic:
down-counting, reload, exact 1500 ms at the PIT input frequency, RTT units,
invalid reads and a stuck counter. The IRQ tick counter is not needed.

The focused QEMU acceptance uses `-nic user,model=e1000`, obtains the normal
QEMU user-network DHCP address `10.0.2.15`, and requires four ICMP replies from
the QEMU gateway `10.0.2.2`. The negative test then pings an unoccupied local
virtual address `10.0.2.99`, requires the shell to report a failure after the
1500 ms ARP deadline (with host scheduling tolerance), and requires another
successful gateway ping. A separate boot with an E1000 connected only to an
isolated QEMU hub checks the missing-DHCP 3000 ms deadline and shell recovery.
DNS and silent ICMP end-to-end paths still need separate focused acceptance.

On the October baseline `d75865a3022e698849b37fbf5bf615ef30b96a7f`, the
new ARP-failure regression timed out waiting for the next prompt. With the
polled-clock fix, the regression returns and the following gateway ping works.
The host timings demonstrate virtual behavior only; they are not physical
performance claims.

The intended physical interactive tests are:

```text
ping 1.1.1.1
ping google.de
```

A successful QEMU test is not a substitute for physical Cthulhu evidence.

## CI serial-capture compatibility (2026-12-25)

After the explicit guest ISA correction, 26 of 27 workflows passed. The M69
Ubuntu 26.04 run (including its single retry) reached `boring-shell ready` but
waited indefinitely for the first prompt. It did not reach a `ping` command.
The exact distribution GCC 15.2.0 and QEMU 10.2.1 packages passed the unchanged
network acceptance locally when the host drain used GNU coreutils.

The host test had relied on `stdbuf -o0 tr -d '\r'`. With Ubuntu's
uutils/Rust `tr` 0.10.0, a small newline-terminated chunk is visible, but a
subsequent prompt without a newline remains buffered until EOF even under GNU
`stdbuf -o0`. This is a host capture mismatch, not a missing guest prompt.
The acceptance now uses a small Python byte-stream drain: read available bytes,
remove CR as before, and write immediately without line or block buffering.
An independent host regression verifies that a non-newline prompt arrives while
the input stays open, plus CR filtering and EOF behavior. The guest CPU, kernel,
network devices, positive/negative ping conditions, and deadlines remain
unchanged. No physical-hardware performance claim follows from this fix.

Red/green reproduction used Ubuntu GCC `15.2.0-16ubuntu1`, Ubuntu QEMU
`10.2.1+ds-1ubuntu3.4` and Rust `tr` `0.10.0`: the old drain stopped exactly
after `fd-write: pid 2 fd 1 bytes 23`, matching CI, while the new drain passed
the complete acceptance with the **same ISO** (SHA-256
`4711d3c36c36e89d173181b9db07595c18251b53e24292e97eaa405ef4a0655c`).
The unreachable ARP peer returned after 1579 ms and the isolated no-DHCP case
after 3110 ms on that local run; another gateway ping and shell command passed.
