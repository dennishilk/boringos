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
- validates DNS transaction ID, response/opcode/rcode state, expected DNS
  server path and the exact expanded, case-insensitive A/IN question;
- permits A records only for the queried owner or a bounded CNAME chain from it;
  validates complete declared record layout before returning an address.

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
DNS and silent ICMP end-to-end paths are covered by the separate offline acceptance below.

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


## Offline DNS and silent ICMP acceptance (2026-12-29)

The separate `python3 tests/m69-dns-qemu.py` test uses the same native
`make TEST_MODE=m69-network` shell ISO after the original acceptance.
A Python-owned connected socket pair is passed to the QEMU E1000 socket
backend; the peer processes real Ethernet frames with the QEMU
32-bit network-order length prefix. No host routing, DNS configuration,
public resolver, Internet traffic, privileged setup or guest test hook.

The peer assigns 192.0.2.15 via DHCP (discover/offer/request/ack), advertises
a distinct DNS resolver 192.0.2.53, answers real ARP, verifies the guest's
UDP/53 request, and returns a fixed A record for `echo.boring.test`
(192.0.2.80). Shell output plus peer logs prove four ICMP exchanges.
An out-of-order compressed CNAME/A answer also succeeds. Deliberately
silent DNS, a mismatched transaction ID, a same-ID unrelated question, and
a same-question unrelated answer owner each return DNS failure without
sending an ICMP request. An independent ARP-responsive host 192.0.2.81
receives four echo requests without replying; the shell reports 100% loss.
A successful hostname ping after each negative case proves recovery.

The original resolver accepted a same-ID response with a different
question, then sent four ICMP requests to the unrelated address. The
new parser validates the expanded question (case-insensitive labels),
bounds names to 255 bytes and backward compression to eight jumps,
checks the complete record layout, and follows only owner-matching
A/CNAME answers with at most eight alias hops. Unrelated A records,
cyclic aliases, malformed records and inconsistent A/CNAME ownership
are rejected. This is DNS correlation and bounded parsing, not DNSSEC
or cryptographic authentication; DHCP/ARP/DNS remain spoofable on an
untrusted link. General-purpose UDP/TCP, AAAA, DNS over TCP, public
resolver interoperability, DNSSEC and physical Ethernet remain future
work. The native Live ISO desktop is not a networking acceptance.

The dedicated M69 workflow retains the original numeric/ARP/DHCP test
and adds this acceptance; its serial log, peer-events.json and
per-command commands.json are uploaded as distinct evidence (including
failure diagnostics). Host parser tests also cover owner and question
mismatch, valid compressed CNAME, loops and truncated trailing records.

**Deutsch:** Die neue QEMU-Prüfung arbeitet vollständig offline mit
einem echten virtuellen E1000 und einem lokalen Testpartner. DHCP weist
einen eigenen DNS-Resolver zu; DNS-A und eine begrenzte CNAME-Kette
werden über reale Ethernet-/IPv4-/UDP-Pakete geprüft. Der Kernel
akzeptierte zuvor trotz passender ID eine fremde DNS-Frage. Jetzt prüft
er Frage, Antwortnamen, begrenzte Kompression und die vollständige
Record-Struktur. Stille DNS-Antworten, falsche ID, fremde Frage und
fremder Antwortname werden abgewiesen; erfolgreiches ARP ohne ICMP-
Antwort liefert vier Zeitüberschreitungen. Die Shell erholt sich nach
jedem Fehler. Das ist weder ein physischer Hardwaretest noch DNSSEC
oder ein Test öffentlichen Internets.

## Native synchronous UDP exchange

Syscall 47, `BORING_SYS_NET_UDP_EXCHANGE`, is an intentionally narrow
first application interface. The native runtime call
`boring_net_udp_exchange(host, host_length, &request)` accepts a numeric
IPv4 address or bounded DNS name and a version-1 in/out structure:
nonzero remote port, transmit length and receive capacity each 0–1472,
reserved field zero, byte array. A nonnegative return is the exact
received length (including zero); only those payload bytes are replaced.
The kernel validates the entire writable structure and copies input
before network activity; malformed fields return EINVAL, no supported
NIC ENOTSUP, DHCP/link/ARP failure ENETUNREACH, DNS failure ENOENT,
silence ETIMEDOUT, too-small receive capacity EMSGSIZE (no truncation or
partial copy), and driver/clock errors EIO. After sending, the polled PIT
limits response waiting to 2500 ms; DHCP, DNS and ARP have their existing
separate bounded setup deadlines. No reply is guaranteed by UDP.

`udp <IPv4|hostname> <port> <rx-max> <text>` is a native shell example;
omit text for an empty datagram. The CLI displays response hex rather
than interpreting untrusted terminal control codes. The shell's datagram
buffer lives in its private BSS to preserve its one-page guarded stack;
the kernel uses its trusted syscall stack. There is no per-process socket
state or resource to leak on exit: each call owns the polled NIC until it
returns on the existing single-CPU interrupt-masked syscall path.
Application source ports advance through 32768–49151, disjoint from DNS
49152–65535 and DHCP 67/68. The receive path checks IP addresses, source and
destination ports, local destination MAC, UDP length/checksum and IPv4
header checksum/fragment constraints using the existing packet parser.
IPv4 zero UDP checksum is legal. The port sequence wraps; correlation is
not authentication and stale packets cannot in general be distinguished
from valid replies after reuse. No retries, fragmentation, listen,
concurrent descriptors, asynchronous reception or TCP. Independent
sockets will require common RX dispatch and bounded kernel-owned queues.

The existing isolated E1000 acceptance adds real application datagrams:
a binary response after five deliberately mismatching/malformed replies,
zero-length and 1472-byte response, short capacity, silence, stale port after timeout,
directed broadcast rejection and a successful DNS/ping on the same guest.
The peer records actual source ports, requests and individual responses
alongside exact shell output. This is virtual acceptance only, not public
Internet, physical Ethernet or the graphical desktop networking path.

**Deutsch:** Der native Systemaufruf 47 sendet pro Aufruf genau ein
IPv4-Unicast-Datagramm und empfängt höchstens eine passende Antwort
(0–1472 Bytes). Die Antwort ersetzt nur die empfangenen Bytes im
Anwendungspuffer. Fehlende Antwort nach 2500 ms und zu kleiner
Empfangspuffer liefern unterschiedliche Fehler; DHCP, ARP und DNS
haben separate begrenzte Wartezeiten. Der Shell-Befehl zeigt Bytes
hexadezimal, damit fremde Antworten keine Steuersequenzen auslösen.
Der isolierte QEMU-Test prüft falsche Adressen/Ports, Prüfsummen,
Fragmente, leere Antworten, ausbleibende Antworten und Erholung.
Das ist bewusst noch kein allgemeiner Socket; für mehrere offene
Verbindungen braucht es später einen gemeinsamen Empfangsverteiler.
Physische Netzwerkkarten, öffentliches Internet und Desktop-Netzwerk
sind nicht abgenommen.

## Connected native UDP endpoints

Syscalls 48–50 add process-owned, connected UDP descriptors while keeping
syscall 47 unchanged. `boring_udp_connect(host, host_length, port)` returns
a normal FD for an IPv4 unicast peer; `boring_udp_send(fd, bytes, length)`
and `boring_udp_receive(fd, bytes, capacity)` return exact datagram lengths
(including zero) or a negative error. Use `boring_fd_close(fd)` to release
the endpoint. Generic FD read/write, stdio cloning, listening, arbitrary
bind, background receiving, scheduler integration, IPv6 and TCP are not
supported for these endpoints. Allocation is limited to eight globally,
independent of the existing per-process FD limit. FD table destruction
also closes the endpoint; no inheritance. Host/port, lengths, FD owner,
and writable output are validated before network I/O/dequeue.

Descriptor local ports rotate in the explicitly native API range
16384–32767, disjoint from synchronous exchange 32768–49151, DNS
49152–65535 and DHCP 67/68. The allocation search skips live ports and
has a fixed upper bound. Reuse after wrap is not packet authentication.
One common receive seam in `poll_frame` dispatches correctly addressed,
checksum-checked, nonfragmented datagrams by the complete IP/port tuple
before any scratch buffer is reused. Each endpoint has a four-record FIFO
with 1472-byte datagram storage per record. Full queues drop the newest
datagram; a short receive buffer returns EMSGSIZE without consuming the
head. An unavailable response returns ETIMEDOUT after the existing
2500 ms polled deadline. Pending packets enter queues only when the NIC
is polled (including during ARP, DHCP, DNS, ICMP and syscall 47); no
background processing or guarantee against hardware-ring overflow.
All mutation uses the existing single-CPU interrupt-masked kernel path.

Shell examples: `udps open <host> <port>`, `udps send <fd> <text>`,
`udps recv <fd> <max>`, `udps close <fd>`; empty send is valid and
responses print hex. `udps check-buffer <fd>` is a diagnostic of the
invalid user-output boundary, not a normal receive. The isolated test
peer deliberately returns B before A; each descriptor receives its own
bytes, even with both connected to the same IP/port. A pending reply
survives DNS/ping and a different synchronous exchange to the identical
peer. It also checks malformed packets, MTU-sized binary response,
FIFO overflow, short and invalid output buffers, timeout, empty
datagram, stale reply after close/reopen and actual process exit/
respawn with all eight endpoint slots reclaimed. Host checks exercise
port wrap, table ownership and queue exhaustion. All are virtual or host
tests, not confirmation of physical hardware, Internet or desktop networking.

**Deutsch:** Die Systemaufrufe 48–50 bieten verbundene UDP-Endpunkte als
prozesseigene Deskriptoren. Pro Endpunkt gibt es vier begrenzte
Datagramm-Puffer; bei voller Warteschlange wird das neueste Datagramm
verworfen. Ein zu kleiner Puffer erhält EMSGSIZE und lässt das älteste
Datagramm in der Warteschlange. Die Ports sind von synchronem Austausch,
DNS und DHCP getrennt. Der gemeinsame Empfangspfad verteilt passende
Pakete beim Polling, auch wenn gerade ein anderer Netzwerkaufruf läuft.
Zwei Deskriptoren am selben Peer, umgekehrte Antwortreihenfolge,
verzögerte Antworten während DNS/Ping und simultanem synchronem Austausch,
Fehlerpfade und Ressourcenfreigabe beim Prozessende werden isoliert
geprüft. Keine POSIX-Kompatibilität, kein Hintergrundempfang und kein TCP.

## TCP receive foundation and bounded active-open probe

The freestanding `tcp_rx.c` module validates IPv4/TCP length, IP and
mandatory TCP pseudo-header checksums, reserved/fragment bits, nonzero
ports, TCP data offset and option framing. An exact tuple and sequence
model retains in-order bytes in a 2920-byte ring; partial reads do not
lose the suffix, FIN consumes sequence space and EOF follows the last
byte. Host tests cover malformed packets, sequence wrap, reset and
window capacity.

Syscall 51 (`boring_tcp_probe`, shell `tcpcheck <host> <port>`) is a
**synchronous on-link diagnostic**, not a TCP socket. It resolves the
peer with the existing DNS/ARP path, sends a SYN (window 2920, MSS 1460),
accepts only a valid matching SYN-ACK and sends an empty ACK. If the
peer replays the original SYN-ACK before data, the guest acknowledges
again without advancing state. All polling uses the common E1000
receive path, preserving ARP and owned UDP queues. The probe allows two
SYN retransmissions (1 s and 2 s) within one 3.5 s TCP deadline after
separate bounded DHCP/DNS/ARP setup. The receive result is up to 64 bytes
through peer FIN, using two-byte reads internally after FIN; the caller
receives the complete binary result or a distinct error. No local
application data is sent. A matching RST gives ECONNRESET, silence
ETIMEDOUT, oversized reply EMSGSIZE. On completion or established
failure the diagnostic aborts with RST; **not graceful local FIN**.

Source ports 49152–65535 are never reused for a probe in one boot;
exhaustion returns an error. Initial sequence values use a boot-local
serial and PIT sample, not cryptographic randomization. This is only
for trusted on-link diagnostic peers, not for untrusted/public traffic.
Normal connection management, secure ISNs, route-wide interoperability,
FD ownership, user stream read/write, window update frames on drain,
out-of-order reassembly, overlap handling, full flow/congestion control,
data retransmission, local FIN/TIME-WAIT and background RX are future
work. This is not a full RFC 9293 implementation and does not establish
HTTP, HTTPS, Internet or physical/Live-desktop networking.

The offline E1000 fixture independently checks every guest TCP checksum,
SYN options/window, tuple, sequence and cumulative acknowledgment.
It sends wrong ACK/port/IP/checksum before valid SYN-ACK, simulates a
lost final ACK by replaying the valid SYN-ACK, then sends seven binary
bytes split 3+4 with FIN. It requires the guest to ACK the data and FIN
before abortive teardown; exact hexadecimal shell output cannot
confuse binary bytes with terminal control sequences. An existing UDP
descriptor receives a datagram while TCP polls. Separate cases cover
silent SYN (three identical attempts), matching reset, successful retry
established silence, oversized reply (65 bytes) and empty FIN, with DNS/ping recovery in the same shell.
Host tests retain malformed packet, duplicate FIN and zero-window tests.

Protocol reference: [RFC 9293](https://www.rfc-editor.org/rfc/rfc9293.html).

**Deutsch:** `tcpcheck <host> <port>` (Syscall 51) ist ein synchroner
TCP-Diagnosetest für vertrauenswürdige Gegenstellen im lokalen Subnetz.
SYN/SYN-ACK/ACK, wiederholtes SYN bzw. SYN-ACK, sieben Binärbytes in
zwei Segmenten und FIN werden über echte E1000-Pakete im isolierten
QEMU-Netz geprüft. Der Kernel liest intern in 2-Byte-Schritten, gibt
aber nur den vollständigen empfangenen Inhalt (max. 64 Bytes) bei
Peer-EOF an den Userspace weiter. Timeout, Reset und zu große Antwort
sind Fehler. Ein RST beendet den Test, kein reguläres lokales FIN.
Der TCP-Teil wartet höchstens 3,5 s zuzüglich separat begrenzter
Adressauflösung. Kein dauerhafter TCP-Deskriptor, kein Anwendungs-Senden,
keine vollständige TCP-Fluss-/Staukontrolle, keine sichere ISN-Erzeugung,
kein Internet-, HTTP-, physischer oder Live-Desktop-Netzwerknachweis.
