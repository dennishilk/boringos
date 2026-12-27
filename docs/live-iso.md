# Live ISO: volatile BoringFS desktop

This additive boot path is separate from the physically accepted M61/M63 persistent USB image. The Limine loader supplies two modules: the native PID 1 ELF and the validated BoringFS bundle containing the regular desktop programs. The kernel accepts exactly these two bounded, non-overlapping modules, copies the BoringFS seed into dedicated RAM, and registers only `ramroot`. The existing writable BoringFS VFS is used; there is no RAMFS substitute, Linux userspace or host filesystem.

The live desktop initializes the existing xHCI HID path, uses the real Ring 3 display and BoringWM applications, and does not initialize or register AHCI, VirtIO block or USB mass-storage roots. The power-control flush path sees only the RAM block device. An invalid or absent module, allocation failure or invalid filesystem stops boot instead of falling back to an internal or boot disk. The RAM block has a deliberately bounded 8 MiB seed limit within the current 16 MiB kernel heap. Writes are synchronous in RAM and disappear on reboot.

## Build and verify

On Arch Linux install the regular dependencies (`base-devel`, `git`, `curl`, `libisoburn`, plus `qemu-system-x86` and `edk2-ovmf` for QEMU validation). Run from the repository root:

```sh
make iso-live
(cd build && sha256sum -c BoringOS-Live.iso.sha256)
python3 tests/live-iso-qemu.py
```

The build produces `build/BoringOS-Live.iso`, `build/BoringOS-Live.iso.sha256`, and `build/BoringOS-Live-build-info.txt`. The ISO contains the original build metadata in `/BUILD-INFO.txt`; it identifies the source commit, whether the working tree was dirty, kernel version and UTC build time. The build recompiles live guest objects in a separate `build/live/` directory, keeps the pinned Limine download, validates BoringFS, and compares each embedded executable with its built ELF. It never replaces the existing persistent USB image.

The QEMU acceptance uses OVMF, xHCI and the actual ISO copied byte-for-byte to a **writable** disposable USB image. SATA and VirtIO disks also contain valid BoringFS seeds, are writable, and are deliberately not selected as root. The test drives the guest via USB keyboard, writes and reads a file in the native terminal, verifies the rendered terminal text, launches Edit and Files, boots the same image again, verifies the file is absent, and compares whole-file SHA-256 for all three attached images and the ISO before/after. It does not expose host disks. The test requires OVMF_CODE_4M.fd and OVMF_VARS_4M.fd (default /usr/share/OVMF/, override `OVMF_CODE` and `OVMF_VARS` on other distributions).

The same acceptance also mutates only known ISO file extents on disposable copies of the actual hybrid image: absent root module in the Limine configuration, incorrect root module tag, corrupt BoringFS superblock, and corrupt PID 1 ELF magic. These cases must reach the kernel's explicit rejection and halt, not merely fail to boot in firmware or time out. Valid, writable BoringFS on a second USB disk, SATA and VirtIO are present for each negative boot; no native userspace or persistent root may start. All attached images and the unmodified source ISO must remain byte-identical. The workflow retains the rejection serial logs with the successful ISO; the damaged images are never distributed.

**DE:** Der QEMU-Test prüft zusätzlich vier gezielt beschädigte Kopien: fehlendes RAM-Root-Modul, falsche Modulkennung, beschädigter BoringFS-Superblock und ungültiger PID-1-ELF-Header. Der Kernel muss jeweils ausdrücklich ablehnen und anhalten. Ein gültiges, beschreibbares BoringFS auf einem zweiten USB-Datenträger, SATA und VirtIO darf nicht als Ersatz verwendet oder verändert werden. Die Original-ISO bleibt unverändert. Die CI archiviert die seriellen Ablehnungsprotokolle, nicht die beschädigten Abbilder.

## Initial local verification (2026-12-26)

- 546 BoringFS VFS/module/RAM block host checks passed, including original rollback checks.
- QEMU 10.0.13 / OVMF: the actual hybrid ISO booted directly from a writable xHCI USB copy twice. The native terminal rendered the written file in the first session and `cat: cannot open` after the second boot. The writable attached USB, AHCI/SATA and VirtIO images remained byte-identical.
- Existing M37 desktop startup/drain QEMU acceptance passed; existing M61 persistent USB desktop build and host contracts passed. No new physical or M61 two-boot hardware claim.

## Downloads and limits

The Live ISO workflow uploads a build only after its dedicated host and QEMU checks succeed. Use the successful [BoringOS Live ISO workflow runs](https://github.com/dennishilk/boringos/actions/workflows/live-iso.yml), select the desired exact commit, and download the corresponding `BoringOS-Live-<commit>` artifact. GitHub sign-in is required for Actions artifact downloads and the configured retention is 28 days (subject to repository limits). No release tag or permanently public download is created. Check the other workflows for the same commit separately before treating the whole development state as accepted.

This remains an experimental 800×600 native desktop boot path with the compact existing BoringFS bundle (not a general-purpose large RAM volume). The M69 network acceptance remains a separate shell boot path; network initialization in this desktop is not claimed. Physical hardware, firmware variations, Secure Boot and Ventoy have not been accepted; no claim is made for those. The M68 physical hardware reference remains unchanged. Make a separate disposable USB only after verifying the image checksum, and never write an image to a drive with data you need.
