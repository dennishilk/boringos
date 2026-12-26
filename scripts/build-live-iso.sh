#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"
OUT=build/live
ISO=build/BoringOS-Live.iso
USER_FLAGS='-Iuser/runtime/include -Ikernel/include -DBORING_M54_USB_ONLY_DESKTOP=1'
mkdir -p "$OUT"
# Isolated tree: never replace persistent USB or existing test images.
# Remove old publishable output before a new build; publish only the completed ISO.
rm -f "$ISO" "$ISO.sha256" build/BoringOS-Live-build-info.txt
# The existing Makefile does not track every transitive header dependency.
# Rebuild live guest objects on each invocation, retaining verified Limine deps.
rm -rf "$OUT/kernel" "$OUT/user"
rm -f "$OUT/kernel.elf"
make BUILD_DIR="$OUT" TEST_MODE=live-desktop RUNTIME_USER_CPPFLAGS="$USER_FLAGS" \
    boringfsck user-boringfetch user-shell user-boring-terminal user-boringwm \
    user-boring-edit user-cat user-boring-files "$OUT/user/boring-init-desktop.elf"
cc -Ilibs/boringfs/include -std=c11 -fno-builtin \
    -Wall -Wextra -Wpedantic -Werror -Wconversion -Wshadow \
    -Wstrict-prototypes -Wmissing-prototypes tests/boringfs-m40-bundle.c \
    libs/boringfs/codec.c libs/boringfs/validate.c -o "$OUT/root-builder"
"$OUT/root-builder" "$OUT/live-root.bfs" "$OUT/user/boringfetch.elf" \
    "$OUT/user/boring-terminal.elf" "$OUT/user/boring-shell.elf" \
    "$OUT/user/boring-display-wm.elf" "$OUT/user/boringwm.elf" \
    "$OUT/user/boring-edit.elf" "$OUT/user/cat.elf" "$OUT/user/boring-files.elf"
"$OUT/boringfsck" "$OUT/live-root.bfs" > "$OUT/root-validation.txt"
grep -Fx 'Status: VALID' "$OUT/root-validation.txt"
# Verify every user program byte-for-byte before ISO packaging.
for name in boringfetch boring-terminal boring-shell boring-display boringwm boring-edit cat boring-files; do
    elf="$name"
    [ "$name" != boring-display ] || elf=boring-display-wm
    "$OUT/boringfsck" --cat "/bin/$name" "$OUT/live-root.bfs" > "$OUT/embedded.elf"
    cmp "$OUT/embedded.elf" "$OUT/user/$elf.elf"
done
rm -f "$OUT/embedded.elf" "$OUT/pending.iso"
{
    printf 'commit=%s\n' "$(git rev-parse HEAD)"
    if [ -n "$(git status --porcelain --untracked-files=normal)" ]; then
        printf 'source_tree=dirty\n'
    else
        printf 'source_tree=clean\n'
    fi
    version=$(sed -n 's/.*serial_write_string("\(BoringKernel [0-9.]*-dev\)\\n");/\1/p' kernel/core/entry.c)
    test -n "$version"
    printf 'version=%s\n' "$version"
    printf 'built_utc=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf 'root=volatile BoringFS in RAM\n'
    printf 'root_bundle_validation=PASS\n'
    printf 'physical_validation=NOT_TESTED\n'
    printf 'boot_validation=run tests/live-iso-qemu.py separately\n'
} > "$OUT/build-info.txt"
make BUILD_DIR="$OUT" TEST_MODE=live-desktop ISO="$OUT/pending.iso" \
    ISO_BUILD_INFO="$OUT/build-info.txt" RUNTIME_USER_CPPFLAGS="$USER_FLAGS" \
    "$OUT/pending.iso"
mv "$OUT/pending.iso" "$ISO"
(cd build && sha256sum BoringOS-Live.iso > BoringOS-Live.iso.sha256)
cp "$OUT/build-info.txt" build/BoringOS-Live-build-info.txt
