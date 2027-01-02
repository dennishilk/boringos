# Development chronicle

## 1 January 2027 – Defensive TCP receive foundation
A bounded IPv4/TCP decoder and stream-state model pass 370 host checks,
including checksums, sequence wrap, partial reads, FIN/EOF, reset and
buffer capacity. This reviewed revision is host-tested only; no
on-wire TCP connection is claimed.
[28/28 workflows, commit](https://github.com/dennishilk/boringos/commit/b53d4bbe8e53bb91fd28bd6783a42d52bc25cccb).

## 31 December 2026 – Connected native UDP endpoints
Eight process-owned endpoints now have independent bounded queues. The
offline E1000 peer and guest evidence (83 commands, 190 events) verify
reversed reply ordering, DNS/ping and synchronous UDP interleaving,
hostile packets, short buffers, queue overflow and cleanup after shell exit.
[28/28 workflows, commit](https://github.com/dennishilk/boringos/commit/3b140bddb8d3a28cf9338c3edacd4a2ce4da2d8b);
[QEMU evidence](https://github.com/dennishilk/boringos/actions/runs/52909216260).
Receiving remains poll-driven; TCP and physical networking are not confirmed.

## 30 December 2026 – Native UDP application interface
The shell and native applications can send a UDP datagram and receive
one matching response through a new syscall. The isolated QEMU E1000
network verified replies from zero to 1472 bytes, rejected hostile and
stale replies, and covered short buffers, silence and DNS/ping recovery.
[28/28 workflows, commit](https://github.com/dennishilk/boringos/commit/18aef73b4cc02c03b9be33c33587165c1b49f368);
[QEMU evidence](https://github.com/dennishilk/boringos/actions/runs/52685111976).
This accepted revision is a synchronous exchange, not a general socket.

## 29 December 2026 – Native DNS end-to-end acceptance
An isolated E1000 QEMU test with its own DHCP/DNS peer proves A and
bounded CNAME resolution followed by ping. A previously accepted reply
with a matching ID but unrelated question is now rejected. DNS and ICMP
silence return bounded timeouts and the guest recovers.
[28/28 workflows, commit](https://github.com/dennishilk/boringos/commit/feaf93d493ea1315901262d18437d9afeb2af423);
[QEMU evidence](https://github.com/dennishilk/boringos/actions/runs/52456830211).
Physical Ethernet and public Internet remain unverified.

## 28 December 2026 – Versioned website data source
Project status, roadmap, chronicle and authentic QEMU captures now
live in the BoringOS repository. The JSON exporter distinguishes source
commit, historical hardware acceptance and verified CI builds; actual
CI ZIP import passed. [28/28 workflows, commit](https://github.com/dennishilk/boringos/commit/f9afc2710f940f0a12f39da5f89430f78bcf52ac).
No changes to the website repository or server.

## 27 December 2026 – Live ISO: fail-closed safety
Four damaged copies (missing root module, wrong tag, corrupt BoringFS and
invalid PID 1 ELF) reached explicit kernel rejection in QEMU. Valid writable
USB, SATA and VirtIO disks remained unchanged. Two normal boots continued to
verify the native desktop and loss of temporary files on reboot.
[28/28 workflows, commit](https://github.com/dennishilk/boringos/commit/933809ff4be1c38e9262d64cf407298c460a9136);
physical hardware and Ventoy are not confirmed.

## 26 December 2026 – First self-contained Live ISO
BoringWM with Terminal, Edit and Files starts via UEFI without a separate root
image. BoringFS is writable in RAM; the existing persistent USB path remains
separate. GitHub Actions builds and tests the image.
[28/28 workflows, commit](https://github.com/dennishilk/boringos/commit/5de3f8ca7154babdc14e6a337e7a376b2bc2aec9).

## 25 December 2026 – Robust networking deadlines
M69 no longer waits indefinitely when a response is absent: the PIT counter
is polled independently of timer interrupts. Host and QEMU checks cover
unreachable peers, recovery and an isolated link without DHCP.
[27/27 workflows, commit](https://github.com/dennishilk/boringos/commit/c37bc7c24bf0c882148e9b669f252dfb0ab5bf61).
End-to-end DNS, TCP and physical Ethernet remain pending.

## 16 September 2026 – M68 physical reference
Dennis confirmed the native 1920×1080 desktop, keyboard and mouse on Cthulhu.
This is a [historical reference](https://github.com/dennishilk/boringos/commit/7a9594508bc02b6a5c8d5d13c2ed5c858c9cb54e),
not physical acceptance of later commits.
