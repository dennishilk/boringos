# BoringOS

[English](README.md)

BoringOS ist ein experimentelles **eigenständiges Desktop-Betriebssystem** für x86_64, das von Grund auf um den eigenen Kernel **BoringKernel** gebaut wird.

Es ist **kein Linux**, **kein BSD** und verwendet keinen Kernel eines anderen Betriebssystems. Die von BoringOS entwickelten Systemkomponenten sind hauptsächlich in **C** geschrieben; kleine isolierte x86_64-Assembly-Anteile gibt es dort, wo die Architektur sie verlangt.

> boring is not a bug.  
> it's the entire operating system now.

## Experimentelle Live-ISO (Root ausschließlich im RAM)

Maschinenlesbarer Projektstatus, Roadmap, zweisprachige Chronik, Screenshot-Nachweise und Build-Metadaten: [Website-Datenquelle](website/README.md). Quellcommit, geprüfte Live-ISO und physische Referenz bleiben getrennt.

`make iso-live` erzeugt `build/BoringOS-Live.iso` mit dem nativen BoringWM-Desktop, Terminal, Edit, Files, Shell und den regulären BoringFS-Programmen direkt im ISO. Keine separate Root-Datei und keine Installation: Das schreibbare Root-Dateisystem wird in den RAM kopiert und beim Neustart verworfen. Der Live-Pfad registriert keine physischen Datenträger als beschreibbare Blockgeräte. Der bestehende persistente USB-Build bleibt unverändert.

Unter Arch Linux: `base-devel`, `git`, `curl`, `libisoburn` sowie für QEMU `qemu-system-x86` und `edk2-ovmf`. Prüfe `(cd build && sha256sum -c BoringOS-Live.iso.sha256)`. Details zum echten UEFI-USB-QEMU-Test und den Build-Metadaten zum jeweiligen Commit: [Live ISO](docs/live-iso.md). Erfolgreiche [Live-ISO-Workflows](https://github.com/dennishilk/boringos/actions/workflows/live-iso.yml) stellen das zeitlich begrenzt verfügbare, GitHub-Anmeldung erfordernde Artefakt erst nach den zugehörigen Host- und QEMU-Tests (einschließlich Ablehnung beschädigter Module bei unveränderten Datenträgern) bereit; die übrigen Prüfungen des Commits sind separat zu kontrollieren. Physische Hardware, Secure Boot und Ventoy sind nicht bestätigt.

## Aktueller Stand

```text
BoringKernel 0.0.62-dev
M69: native Netzwerkbasis (QEMU-getestet, physische NIC offen)
M68: physischer 1920x1080-Desktop + begrenzte Display-Damage-Regionen (physische Basis)
```

Die aktuelle physische Grundlage ist auf der echten Workstation **Cthulhu** bewiesen. BoringOS bootet sein natives schreibbares USB-System, verwaltet die relevanten xHCI-Controller unabhängig, enumeriert den echten Genesys-Logic-USB-Hub, nimmt die daran angeschlossene ROCCAT-Maus über den nativen xHCI-/HID-Pfad an, hält die direkte Holtek-USB-Tastatur funktionsfähig und betreibt den nativen BoringWM-Desktop mit BoringTerminal, BoringEdit und BoringFiles.

Die autoritative M66-USB/HID-Recovery-Basis bleibt eingefroren unter:

```text
freeze/m66-physical-hid-recovery-2026-09-08
bd3f181d24547189b004328aea54c54fd194fc96
TREE: 96f5b177a5afa8ea24c9f94168117ce09c1c8507
Artifact: 10055706794
RAW: 100663296 Bytes
SHA256: 83e22073a408fa45474b409804c4b29932b4451ce68ec87c8d21681d948858f8
```

### Physische Cursor-/Fokus-Reaktionszeit — abgenommen am 10.09.2026

Nachdem die M66-Basis stabil war, ließ sich das verbleibende physische Mausproblem auf den Software-Present-Pfad statt auf USB/HID eingrenzen. Eine normale Pointer-Bewegung löste zuvor einen vollständigen 800x600-Software-Compose samt vollständiger Framebuffer-Kopie aus. Bei Pointer-Fokuswechseln wurden außerdem synchron unveränderte `CONFIGURE`-Nachrichten an Clients geschickt; die nativen Clients antworteten mit `COMMIT`, was indirekt zusätzliche Full-Frame-Presents auslöste und weitere Mausbewegungen kurz blockierte.

Der abgenommene Fix lässt USB/HID, Pointer-Semantik, GOP-Modus und Auflösung unverändert. Normale Cursorbewegungen restaurieren und präsentieren nur noch die begrenzten alten/neuen 6x12-Cursorregionen. Pointer-erzeugte Fokuswechsel bestätigen Input zuerst, aktualisieren Fokus-Metadaten atomar, vermeiden unveränderte Client-`CONFIGURE`-Roundtrips, fassen ausstehende Fokus-Paints auf den neuesten Zustand zusammen und präsentieren die begrenzten Fokusrahmen-Regionen erst dann, wenn Input-/IPC-Arbeit frei ist.

Auf dem physischen Cthulhu sind damit beide beobachteten Latenzformen verschwunden: Normale Cursorbewegung reagiert jetzt so direkt wie auf dem Sway-Desktop des Nutzers, und beim kontinuierlichen Kreuzen zwischen Fenstern bleibt der Pointer nicht mehr an der Fenstergrenze stehen, während der Fokusrahmen gezeichnet wird.

Der exakte physisch akzeptierte Runtime-Stand ist eingefroren unter:

```text
freeze/mouse-present-latency-physical-2026-09-10
c5ded88e3d473162b94f963d9509394246ef782c
TREE: 8a8c01fa61670f8085d8259c7635072d7317f36e
Artifact: 10154738768
RAW: 100663296 Bytes
SHA256: 6ac9e6096849ea4e906f0c70a322a8599de163bec34499bdd8794f6b202ce26f
```

QEMU bleibt die automatisierte Regression-Plattform; USB-Topologie, Hub-verbundene Maus, Pointer-Fokus sowie der Low-Latency-Cursor-/Fokus-Present-Pfad sind zusätzlich physisch auf Cthulhu bewiesen.

### M68: höhere Auflösung und Display-Damage

Der M68-Boot-Eintrag bevorzugt `1920x1080x32` und bietet weiterhin einen auswählbaren `800x600x32`-Fallback. Die abgenommene M61-Boot-Konfiguration bleibt davon getrennt und unverändert. Auf dem physischen Cthulhu funktionierten der 1920x1080-Desktop, Tastatur und Maus; die Cursor-Reaktionszeit blieb gut. Das Öffnen mehrerer Terminalfenster war weiterhin spürbar aufwendig. Die physische Referenz ist `freeze/m68-1080p-physical-2026-09-16` bei `7a9594508bc02b6a5c8d5d13c2ed5c858c9cb54e`.

M68 ergänzt begrenzte Komposition und Framebuffer-Presents für Client-Damage und Änderungen am Fensterlayout. Ältere vollständige `COMMIT`-Anfragen verwenden weiterhin einen Full-Present. Die anschließende Wallpaper-Schleifenoptimierung bei `e5480ff7396cb21ffbc364aae8855e558e4858a1` bestand die automatisierten Regressionstests; für genau diese Revision ist hier noch kein eigener physischer Test dokumentiert.

## Was heute wirklich läuft

```text
UEFI / QEMU oder physischer Cthulhu
        ↓
      Limine
        ↓
   BoringKernel
        ↓
PMM / VMM / Heap / IDT / Scheduler
        ↓
dynamische Prozess- + Task-Objekte
        ↓
Ring 3 + natives SYSCALL/SYSRETQ-ABI
        ↓
VFS + schreibbares BoringFS
        ↓
Multi-xHCI / USB-Hubs / HID / USB Mass Storage
        ↓
     boring-init
        ↓
  boring-display
        ↓
     BoringWM
        ↓
┌──────────────┬──────────────┬──────────────┐
│BoringTerminal│ BoringEdit   │ BoringFiles  │
│ boring-shell │              │              │
│ boringfetch  │              │              │
└──────────────┴──────────────┴──────────────┘
```

Zu den implementierten Grundlagen gehören physische und virtuelle Speicherverwaltung, Kernel-Heap, Exceptions, PIC/PIT, kooperatives und präemptives Scheduling, unabhängige Prozessadressräume, Ring 3, native Syscalls, ELF64-Userspace, PTYs, File Descriptors, VFS, BoringFS, natives IPC, Shared Buffer, Display-Service, Software-Komposition, BoringWM, native Anwendungen, CPUID/PCI/SMBIOS-Inventar, xHCI-HID, USB Mass Storage, AHCI/SATA-Storage und ACPI-System-Power-Control.

## Nativer Desktop

Der grafische Desktop gehört vollständig BoringOS. Darunter gibt es weder X11 noch Wayland.

Aktuelle Tastenkürzel:

```text
Super+Return   BoringTerminal öffnen
Super+E        BoringEdit öffnen
Super+F        BoringFiles öffnen
Super+J/L      Fokus wechseln
Super+Q        fokussierten Client schließen
```

Der Desktop bleibt absichtlich auch mit **null offenen Fenstern** aktiv. Wird die letzte Anwendung geschlossen, bleibt der leere BoringWM-Desktop bestehen und Anwendungen können anschließend erneut gestartet werden.

BoringTerminal startet eine separat geplante `boring-shell` über ein echtes PTY. BoringEdit lädt und speichert über BoringFS. BoringFiles liest echte VFS-/BoringFS-Verzeichnisse.

## Shell und System-Lifecycle

Die native Shell besitzt Dateisystem-, Identitäts-/Prozess- und Power-Kommandos, darunter:

```text
ls cd pwd mkdir rmdir touch write rm
clear echo history help
uname hostname whoami ps
reboot shutdown
```

Die physische M63-Abnahme bewies einen echten schreibbaren USB-Root-Lifecycle auf Cthulhu: Dateien anlegen und schreiben, rebooten, erneut booten, persistierte Daten lesen und anschließend sauber über ACPI S5 ausschalten. `reboot` und `shutdown` synchronisieren zuerst registrierte schreibbare Blockgeräte; keines der beiden Kommandos ist als QEMU-only Magic-Port implementiert.

## Prozess- und Desktop-Kapazität

M62 hat die alten statischen Prozess-/Task-Arrays aus der Runtime-Architektur entfernt.

```text
Prozess-Policy-Limit: 64
Task-Policy-Limit:    64
BoringWM-Clients:     16
WM-IPC-Peers:         16
Display-IPC-Peers:    16
```

Auf Cthulhu wurden physisch **sieben BoringTerminal-Fenster plus BoringEdit und BoringFiles** geöffnet, alles geschlossen, zum leeren Desktop zurückgekehrt und Anwendungen erneut gestartet — ohne Capacity- oder Lifecycle-Fehler. Das sind Policy-Grenzen und keine fest verdrahteten Architektur-Slots.

## Physische Cthulhu-Hardware

```text
CPU:       AMD Ryzen 7 5800X3D
Board:     Gigabyte B550 VISION D
Memory:    32 GiB installiert, über SMBIOS erkannt
Firmware:  AMI / Gigabyte F18d
Display:   1920x1080x32 physisch getestet; 800x600x32 als Fallback
```

Der bewiesene native Input-Pfad ist:

```text
xHCI-Controller
→ USB-Root / Genesys-Logic-Hub
→ HID Interrupt-IN
→ BoringOS-Inputqueue
→ boring-display
→ BoringWM
→ native Shortcuts / Software-Cursor / Pointer-Fokus
```

## USB und Storage

BoringOS unterstützt begrenzte Multi-xHCI-Controller-Ownership, Root-Port- und Downstream-Hub-Topologie, Descriptor Discovery, HID Interrupt-IN und USB Mass Storage über Bulk/BOT/SCSI.

Der physische USB-Root besitzt einen strengen Durability-Pfad. Normale Geräte verwenden SCSI `SYNCHRONIZE CACHE(10)`. Meldet ein Gerät exakt den erwarteten SCSI-Sense-Nachweis dafür, dass dieses Kommando nicht unterstützt wird, schaltet BoringOS auf `WRITE(10)` mit FUA um, statt Flushfehler pauschal zu ignorieren. Andere Transport-, CSW-, Sense- oder FUA-Fehler bleiben harte I/O-Fehler.

Weitere verifizierte Storage-Pfade sind VirtIO Block und begrenztes synchrones AHCI/SATA.

## Grafik heute

BoringOS verwendet aktuell einen **softwaregerenderten Framebuffer-Desktop**.

```text
BoringWM / boring-display Komposition im RAM
        ↓
begrenzte Cursor-/Fokus-/Client-/Layout-Region-Presents, wo möglich
oder Full-Software-Present bei initialen/älteren Full-Frame-Änderungen
        ↓
Firmware-/Limine-Framebuffer
        ↓
GPU-Scanout zum Monitor
```

Der Cursor-Fast-Path präsentiert höchstens die geclippten alten/neuen 6x12-Cursorrechtecke. Reine Pointer-Fokuswechsel verwenden begrenzte Border-Region-Presents und werden hinter bereits bereiter Input-/IPC-Arbeit zurückgestellt. M68 präsentiert auch begrenzte Client-Damage- und geänderte Fensterregionen; die initiale Wallpaper-Aktivierung und ältere vollständige `COMMIT`-Anfragen können weiterhin den ganzen Frame präsentieren.

Es gibt noch keinen nativen AMD-/NVIDIA-/Intel-Modesetting- oder Beschleunigungstreiber. Der bewiesene 1920x1080-Modus ist ein Firmware-/Limine-Framebuffer mit Software-Komposition; native Ultrawide-Auflösung und GPU-Beschleunigung sind spätere Arbeit.

## Natives Netzwerk (M69)

Der aktuelle Entwicklungsstand enthält einen E1000-Polling-Treiber, DHCP, ARP,
IPv4, ICMP und einen begrenzten DNS-A-Record-Abfragepfad. Das native `ping` der
Shell ist in QEMU gegen das virtuelle Gateway getestet, einschließlich eines
nicht erreichbaren ARP-Ziels, erneuter erfolgreicher Kommunikation nach dem
Fehler und eines isolierten Links ohne DHCP. Die Zeitgrenzen nutzen den
vorhandenen PIT-Zähler unabhängig von Interrupts während des Systemaufrufs.
Details: [M69-Netzwerkvertrag](docs/m69-networking.md). Ein separater
isolierter E1000-QEMU-Test belegt DNS-A-Auflösung über den per DHCP erhaltenen
Resolver, begrenzte CNAME-Ketten, die Ablehnung fremder Fragen/Antwortnamen
und begrenzte DNS-/ICMP-Timeouts mit anschließender Erholung. Physisches Ethernet
und öffentliches Internet sind noch nicht bestätigt; allgemeine TCP-Sockets
und Webzugriff sind nicht implementiert. Die physische M68-Referenz bleibt erhalten.

Die native Laufzeit bietet außerdem einen begrenzten synchronen UDP-Austausch
(`boring_net_udp_exchange`, Beispiel: `udp <IPv4|hostname> <port> <rx-max> <text>`).
Er sendet ein IPv4-Unicast-Datagramm und liefert eine passende Antwort oder einen
definierten Fehler. Das ist kein persistenter Socket, Hintergrundempfang oder
Nachweis paralleler Netzwerkkommunikation. Details: [UDP-Vertrag](docs/m69-networking.md#native-synchronous-udp-exchange).

Verbundene native UDP-Endpunkte bieten zusätzlich getrennte
`boring_udp_connect/send/receive`-Aufrufe und das vorhandene FD-Close.
Der gemeinsame gepollte Empfang verteilt Datagramme auch während DNS/Ping
und synchronem UDP-Austausch. Noch keine POSIX-Sockets, kein Empfang im
Hintergrund, keine allgemeinen TCP-Sockets. Details: [UDP-Endpunkte](docs/m69-networking.md#connected-native-udp-endpoints).

Ein [begrenzter TCP-Diagnosetest](docs/m69-networking.md#tcp-receive-foundation-and-bounded-active-open-probe), `tcpcheck <host> <port>`, prüft echte SYN/SYN-ACK/ACK-Pakete und Binärempfang bis Peer-FIN im isolierten E1000-QEMU-Netz. Nur lokales Subnetz, Empfang und RST-Abbruch; kein allgemeiner TCP-Socket, Stream-API oder Internet-Client.

## Aktuelle Grenzen

- gehaltenes Tastatur-Typematic/Key-Repeat auf der physischen USB-Tastatur ist weiterhin ungelöst und bewusst für späteres Input-Polish geparkt;
- das aktuelle Tastaturlayout ist praktisch noch ENG/US und noch kein fertiges DE-Layout;
- der physisch getestete höhere Framebuffer ist 1920x1080; natives 3440x1440 wurde nicht versucht;
- mehrere Fenster bei 1920x1080 zu öffnen, kann noch spürbar aufwendig sein;
- die vollständige praktische Nutzung der installierten 32 GiB auf Cthulhu ist noch zukünftige Arbeit;
- M69-E1000-Netzwerk bisher nur QEMU-getestet; physische NIC-Abnahme, allgemeine TCP-Sockets, Audio, NVMe, SMP-Runtime und native GPU-Treiber stehen noch aus.

Das sind Implementierungsgrenzen und keine als Support verkleideten Versprechen.

## Roadmap ab der physischen M66-Basis

```text
M66 PHYSICAL USB/HID FREEZE
    ↓
Low-Latency-Cursor + Pointer-Fokus  ✅ physisch auf Cthulhu bewiesen
    ↓
1920x1080-Firmware-GOP + begrenztes Client-/Layout-Damage  ✅ physischer M68-Freeze
    ↓
breitere Software-Grafik / Damage / Present; natives Ultrawide später
    ↓
die vollen 32 GiB RAM physisch sinnvoll nutzen
    ↓
M69-Netzwerkbasis (QEMU) → weiterer Netzwerkausbau / NVMe / Audio / SMP
    ↓
irgendwann: eigener AMD-Grafiktreiber

geparktes Input-Polish:
- gehaltenes Typematic / Key-Repeat
- richtiges DE-Tastaturlayout
```

Die detaillierte historische Aufzeichnung liegt in [docs/roadmap.md](docs/roadmap.md).

## Bauen und testen

Der freestanding Guest zielt ausdrücklich auf x86-64-Basis, unabhängig vom
Default des Host-Compilers. Beim Toolchain-Wechsel den Build bereinigen; siehe
[Zielarchitektur und CI-Diagnose](docs/guest-build-target.md).

Der Build verwendet GCC/binutils als freestanding x86_64-Toolchain und eine fest gepinnte Limine-Version.

```sh
make
make run
make test
sh tests/m68-safe-higher-gop-host.sh
```

Die GitHub-Actions-Workflows halten bewusst frühere Milestone-Regressionen am Leben. Sie sind Testabdeckung und keine aktiven Entwicklungsbranches.

## Physische Referenz-Commits

Diese physisch getesteten Stände sind durch ihre exakten Commits festgelegt.
Alle sind bereits Vorfahren von `main`; eigene Freeze-Branches sind für den
Erhalt des Quellcodeverlaufs nicht nötig.

| Prüfstand | Commit |
| --- | --- |
| M61 USB-Desktop | `1e3c0e83e8e9159480782a6be624975ccbe0da3a` |
| M62 dynamische Kapazität | `f8b23490cd2e8e9095f6623d9d8b6230d3111080` |
| M63 Power-Lifecycle | `799d1e6529b8eafead37acc340f3fd18dbb2d655` |
| M66 HID-Recovery | `bd3f181d24547189b004328aea54c54fd194fc96` |
| Maus-Cursor-/Fokus-Latenz | `c5ded88e3d473162b94f963d9509394246ef782c` |
| M68 1920x1080-Desktop | `7a9594508bc02b6a5c8d5d13c2ed5c858c9cb54e` |

Das [Branch-Archivverzeichnis](docs/branch-archive-2026-09-28.md) erfasst alle
historischen Branch-Spitzen, auch nie in `main` gemergte Experimente. Die
Entwicklung läuft auf `main` weiter.

## BoringWM

BoringOS enthält eine eigene native C-Implementierung von BoringWM für den BoringOS-Display-/IPC-Stack.

Das separate Repository [dennishilk/boringwm](https://github.com/dennishilk/boringwm) ist das ursprüngliche Rust-/X11-Projekt und eine Verhaltensreferenz. Es ist keine BoringOS-Abhängigkeit.

## Lizenz

BoringOS steht unter der [MIT License](LICENSE).
