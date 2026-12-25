#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
QEMU=${QEMU:-qemu-system-x86_64}
QEMU_CPU=${QEMU_CPU:-qemu64,apic=off}
TMPDIR_PATH=$(mktemp -d)
SERIAL_BASE="${TMPDIR_PATH}/serial"
SERIAL_IN="${SERIAL_BASE}.in"
SERIAL_OUT="${SERIAL_BASE}.out"
LOG="${TMPDIR_PATH}/serial.log"
QEMU_LOG="${TMPDIR_PATH}/qemu.log"
PID=
CAT_PID=
SERIAL_FD_OPEN=0

stop_vm() {
    if [ "${SERIAL_FD_OPEN}" -eq 1 ]; then
        exec 3>&-
        SERIAL_FD_OPEN=0
    fi
    if [ -n "${PID}" ] && kill -0 "${PID}" 2>/dev/null; then
        kill "${PID}" 2>/dev/null || true
        wait "${PID}" 2>/dev/null || true
    fi
    if [ -n "${CAT_PID}" ] && kill -0 "${CAT_PID}" 2>/dev/null; then
        kill "${CAT_PID}" 2>/dev/null || true
        wait "${CAT_PID}" 2>/dev/null || true
    fi
    PID=
    CAT_PID=
}

cleanup() {
    stop_vm
    rm -rf "${TMPDIR_PATH}"
}
trap cleanup EXIT INT TERM

fail_dump() {
    echo "$1" >&2
    cat "${LOG}" >&2 2>/dev/null || true
    cat "${QEMU_LOG}" >&2 2>/dev/null || true
    exit 1
}

prompt_count() {
    (grep -Eo 'boring@boringos:/[^$]*\$ ' "${LOG}" 2>/dev/null || true) |
        wc -l | tr -d ' '
}

wait_for_prompt() {
    target=$1
    max_attempts=${2:-400}
    attempt=0
    while [ "${attempt}" -lt "${max_attempts}" ]; do
        count=$(prompt_count)
        if [ "${count}" -ge "${target}" ]; then
            return 0
        fi
        if ! kill -0 "${PID}" 2>/dev/null; then
            fail_dump "QEMU exited while waiting for prompt ${target}"
        fi
        if grep -Eiq 'BoringKernel syscall fatal|Fatal exception: controlled halt|triple fault' "${LOG}" 2>/dev/null; then
            fail_dump "kernel failure while waiting for prompt ${target}"
        fi
        attempt=$((attempt + 1))
        sleep 0.1
    done
    fail_dump "timed out waiting for prompt ${target}"
}

# Preserve actual toolchain defaults in CI evidence; guest Makefile flags
# override these, including on hosts whose default target is x86-64-v3.
gcc --version
gcc -Q --help=target | grep -E -- '-march=|-mtune='
"${QEMU}" --version
tr --version | head -n 1
python3 "${ROOT}/tests/serial-drain-host-test.py"
make -C "${ROOT}" TEST_MODE=m69-network

start_vm() {
    rm -f "${SERIAL_IN}" "${SERIAL_OUT}"
    : > "${LOG}"
    mkfifo "${SERIAL_IN}" "${SERIAL_OUT}"
    exec 3<> "${SERIAL_IN}"
    SERIAL_FD_OPEN=1
    # Do not rely on stdbuf changing tr's internal buffering (Rust tr may
    # withhold a prompt until newline/EOF). Preserve the real byte stream.
    python3 "${ROOT}/tests/serial-drain.py" < "${SERIAL_OUT}" > "${LOG}" &
    CAT_PID=$!

    "${QEMU}" \
        -M q35 \
        -cpu "${QEMU_CPU}" \
        -m 128M \
        -cdrom "${ROOT}/build/boringos.iso" \
        -boot d \
        -display none \
        -serial "pipe:${SERIAL_BASE}" \
        -monitor none \
        "$@" \
        -no-reboot \
        -no-shutdown \
        > /dev/null 2> "${QEMU_LOG}" &
    PID=$!
}

start_vm -nic user,model=e1000

wait_for_prompt 1
printf '%s\n' 'ping 10.0.2.2' >&3
wait_for_prompt 2

grep -Fqx 'PING 10.0.2.2 (10.0.2.2) from 10.0.2.15' "${LOG}" ||
    fail_dump 'M69 DHCP/IPv4 identity mismatch'
grep -Fqx '4 packets transmitted, 4 received, 0% packet loss' "${LOG}" ||
    fail_dump 'M69 ICMP echo acceptance failed'

for seq in 1 2 3 4; do
    grep -Eq "^64 bytes from 10\.0\.2\.2: seq=${seq} time=[0-9]+ ms$" "${LOG}" ||
        fail_dump "missing M69 ICMP reply sequence ${seq}"
done

# An unoccupied address in QEMU's private subnet never answers ARP.  A
# positive gateway reply alone would not detect a stalled timeout clock.
# Give the 1500 ms guest deadline generous scheduling slack, but reject
# immediate false expiry as well as a shell that never returns.
monotonic_ms() {
    python3 -c 'import time; print(time.monotonic_ns() // 1000000)'
}
start=$(monotonic_ms)
printf '%s\n' 'ping 10.0.2.99' >&3
wait_for_prompt 3 150
elapsed=$(( $(monotonic_ms) - start ))
[ "${elapsed}" -ge 1200 ] && [ "${elapsed}" -lt 15000 ] ||
    fail_dump "M69 unreachable peer deadline outside tolerance: ${elapsed} ms"
grep -Fqx 'ping: network I/O failed' "${LOG}" ||
    fail_dump 'M69 unreachable peer did not report failure'

# A failed lookup must not poison the driver, ARP cache or shell.
printf '%s\n' 'ping 10.0.2.2' >&3
wait_for_prompt 4
[ "$(grep -Fxc '4 packets transmitted, 4 received, 0% packet loss' "${LOG}")" -eq 2 ] ||
    fail_dump 'M69 reachable peer did not recover after timeout'

printf 'M69 unreachable ARP peer returned after %s ms; gateway recovered.\n' "${elapsed}"
# An entirely isolated link has an actual E1000 NIC but no DHCP server.
# This exercises the 3000 ms timeout from a fresh boot, not a cached lease.
stop_vm
start_vm -netdev hubport,id=isolated,hubid=0 -device e1000,netdev=isolated
wait_for_prompt 1
start=$(monotonic_ms)
printf '%s\n' 'ping 10.0.2.2' >&3
wait_for_prompt 2 150
elapsed=$(( $(monotonic_ms) - start ))
[ "${elapsed}" -ge 2600 ] && [ "${elapsed}" -lt 15000 ] ||
    fail_dump "M69 missing DHCP deadline outside tolerance: ${elapsed} ms"
grep -Fqx 'ping: network unavailable (link or DHCP)' "${LOG}" ||
    fail_dump 'M69 missing DHCP server did not report failure'

# Prove the shell can execute a new command on the same failed network boot.
printf '%s\n' 'echo m69-shell-recovered' >&3
wait_for_prompt 3
grep -Fqx 'm69-shell-recovered' "${LOG}" ||
    fail_dump 'M69 shell did not recover after missing DHCP'

printf 'M69 isolated link without DHCP returned after %s ms.\n' "${elapsed}"
printf '%s\n' 'M69 E1000 DHCP/ARP/IPv4/ICMP QEMU acceptance passed.'
