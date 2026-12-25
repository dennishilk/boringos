# Explicit guest build target (2026-12-25)

The BoringOS guest targets baseline x86-64, as exercised by the existing QEMU
`qemu64,apic=off` acceptance CPU. The CPU running the compiler is not the
CPU contract of the guest. Host-side utilities and native host tests can use
the host toolchain's normal target; freestanding kernel and native Ring-3
objects explicitly use `-march=x86-64 -mtune=generic` (and retain their existing
no-SIMD/FPU and red-zone policies). The independent historical guest build
scripts use the same flags.

## Why this matters

The December 25 exact-head CI run for `4ece7e224e41e3681bea313cc95333c658647080`
showed failures in M38–M47 and M69, all on the `ubuntu-latest` runner. The same
11 workflows passed on the October parent `d75865a3022e698849b37fbf5bf615ef30b96a7f`
when their runner was Ubuntu 24.04. By December, the floating label used
Ubuntu 26.04, GCC 15 and the runner reported QEMU 10.2.1; the suites explicitly
using Ubuntu 24.04 continued to work. See the [runner image manifest](https://github.com/actions/runner-images/blob/ubuntu26/20261214.36/images/ubuntu/Ubuntu2604-Readme.md)
and [M69 failing boot evidence](https://github.com/dennishilk/boringos/actions/runs/51730349225).
The failure occurred immediately after the kernel greeting, before any network
syscall or the changed timeout clock was exercised.

Locally, both the October parent and the December M69 commit reproduce that
same early boot failure with a compiler wrapper injecting `-march=x86-64-v3`
as a simulated host default. QEMU interrupt tracing of the M69 build identified
an invalid-opcode (#UD) at `word_chars` in `kernel/core/cpu_inventory.c`, on the
BMI2 `shrx` instruction, before exception infrastructure is installed. Because
that instruction is not supported on the established `qemu64` CPU model, the
result is a triple fault. With the explicit guest baseline flags, **the same
compiler wrapper, same emulator, and same old CPU model** boot normally and
run the M69 positive/negative network acceptance. This reproduces a real guest
target portability defect that predated the timeout fix; the exact compiler
default on the Ubuntu runner and the effect on all its workflows remain subject
to the new GitHub Actions run. No assertion is made that every CI failure was
proved to have this same underlying cause until that run completes.

The runner labels, boot/network test assertions, guest CPU model, and physical
freeze references are unchanged. The SMBIOS gate described below adds a third
scenario while retaining both entry-format assertions. No new physical test has been
performed. The M69 acceptance prints the compiler's initial target defaults
and the compiler/QEMU versions in its job log so a future runner transition
can be diagnosed without guessing.

## Reproduction (on a compatible x86-64 host)

Use a clean checkout/build directory and a temporary wrapper outside the repo:

```sh
mkdir -p /tmp/boringos-v3-toolchain
cat > /tmp/boringos-v3-toolchain/gcc <<'WRAPPER'
#!/bin/sh
exec /usr/bin/gcc -march=x86-64-v3 "$@"
WRAPPER
cat > /tmp/boringos-v3-toolchain/cc <<'WRAPPER'
#!/bin/sh
exec /usr/bin/cc -march=x86-64-v3 "$@"
WRAPPER
chmod +x /tmp/boringos-v3-toolchain/gcc /tmp/boringos-v3-toolchain/cc
export PATH="/tmp/boringos-v3-toolchain:$PATH"
make clean
sh tests/boot-qemu.sh
sh tests/m69-network-qemu.sh
sh tests/m36-spawn-qemu.sh
python3 tests/m38-desktop-qemu.py
```

The wrapper only simulates the build compiler's initial target setting. It does
not change the QEMU CPU or alter the kernel test assertions. `make clean` is
important after changing compiler/target flags so older objects are not reused.

In addition to the v3-default GCC 14.2 red/green boot reproduction, the fixed
build was independently verified with a rootless GCC 15.3 toolchain using the
same simulated v3 default. Boot, positive M69 gateway ping, unreachable ARP
failure/recovery and the missing-DHCP path passed. M36 spawn, M38 supervision,
M43 CPUID and M44 PCI/VirtIO also passed on the GCC 14.2 fixture. A separate
QEMU 10 machine-default difference surfaced after boot was repaired: the
unqualified q35 can provide SMBIOS 2.x instead of 3.x. The M45 gate retains the
unqualified boot and explicitly exercises both 64-bit and 32-bit entries; all
three configurations passed locally. See [M45 evidence](m45-smbios-platform.md).
