# Entwicklungschronik

## 1. Januar 2027 – Defensiver TCP-Empfangsbaustein
Ein begrenzter IPv4/TCP-Paketparser und ein Stream-Empfangsmodell
bestehen 370 Host-Checks, darunter Prüfsummen, Sequenzüberlauf,
Teillesen, FIN/EOF, Reset und Puffergrenzen. Dieser geprüfte Stand ist
nur host-getestet; keine tatsächliche TCP-Verbindung behauptet.
[28/28 Workflows, Commit](https://github.com/dennishilk/boringos/commit/b53d4bbe8e53bb91fd28bd6783a42d52bc25cccb).

## 31. Dezember 2026 – Verbundene native UDP-Endpunkte
Acht prozesseigene Endpunkte besitzen unabhängige begrenzte Warteschlangen.
Die isolierte E1000-QEMU-Abnahme (83 Kommandos, 190 Paketereignisse)
belegt umgekehrte Antwortreihenfolge, Empfang während DNS/Ping und
synchronem UDP, fehlerhafte Pakete, zu kleine Puffer, Überlauf und
Freigabe beim Prozessende.
[28/28 Workflows, Commit](https://github.com/dennishilk/boringos/commit/3b140bddb8d3a28cf9338c3edacd4a2ce4da2d8b);
[QEMU-Nachweis](https://github.com/dennishilk/boringos/actions/runs/52909216260).
Empfang erfolgt weiterhin per Polling; TCP und physisches Netzwerk sind nicht bestätigt.

## 30. Dezember 2026 – Native UDP-Anwendungsschnittstelle
Die Shell und native Anwendungen können über einen neuen Systemaufruf
je ein UDP-Datagramm senden und eine passende Antwort empfangen.
Im isolierten QEMU-E1000-Netz wurden 0 bis 1472 Bytes überprüft,
einschließlich falscher Antwortpakete, abgelaufener Ports, zu kleiner
Puffer und ausbleibender Antworten. Der anschließende DNS/Ping funktioniert.
[28/28 Workflows, Commit](https://github.com/dennishilk/boringos/commit/18aef73b4cc02c03b9be33c33587165c1b49f368);
[QEMU-Nachweis](https://github.com/dennishilk/boringos/actions/runs/52685111976).
Dieser geprüfte Stand ist ein synchroner Austausch, kein allgemeiner Socket.

## 29. Dezember 2026 – Native DNS-End-to-End-Abnahme
Ein isolierter QEMU-E1000-Test mit eigenem DHCP/DNS-Peer belegt DNS-A
und begrenzte CNAME-Auflösung mit anschließendem Ping. Eine zuvor
akzeptierte Antwort mit passender ID, aber fremder Frage wird nun
verworfen. DNS- und ICMP-Stille führen zu begrenzten Timeouts und
anschließender Erholung. [28/28 Workflows, Commit](https://github.com/dennishilk/boringos/commit/feaf93d493ea1315901262d18437d9afeb2af423);
[QEMU-Nachweis](https://github.com/dennishilk/boringos/actions/runs/52456830211).
Physisches Ethernet und öffentliches Internet bleiben unbestätigt.

## 28. Dezember 2026 – Versionierte Website-Datenquelle
Projektstatus, Roadmap, Chronik und echte QEMU-Bilder liegen im
BoringOS-Repository. Der JSON-Export trennt Quellcommit, historische
Hardwareabnahme und verifizierte CI-Builds; der echte CI-ZIP-Import
war erfolgreich. [28/28 Workflows, Commit](https://github.com/dennishilk/boringos/commit/f9afc2710f940f0a12f39da5f89430f78bcf52ac).
Keine Änderungen am Website-Repository oder Server.

## 27. Dezember 2026 – Live-ISO: Sicherheit auch im Fehlerfall
Vier beschädigte Kopien (fehlendes Root-Modul, falsche Kennung,
beschädigtes BoringFS, ungültiges PID-1-ELF) wurden in QEMU vom Kernel
ausdrücklich abgewiesen. Gültige beschreibbare USB-, SATA- und
VirtIO-Datenträger blieben unverändert. Zwei reguläre Boots prüften weiterhin
den nativen Desktop und den Verlust temporärer Dateien beim Neustart.
[28/28 Workflows, Commit](https://github.com/dennishilk/boringos/commit/933809ff4be1c38e9262d64cf407298c460a9136);
physische Hardware und Ventoy sind nicht bestätigt.

## 26. Dezember 2026 – Erste eigenständige Live-ISO
BoringWM mit Terminal, Edit und Files startet über UEFI ohne separates
Root-Abbild. BoringFS liegt beschreibbar im RAM; die vorhandene persistente
USB-Variante bleibt davon getrennt. GitHub Actions baut und prüft das Abbild.
[28/28 Workflows, Commit](https://github.com/dennishilk/boringos/commit/5de3f8ca7154babdc14e6a337e7a376b2bc2aec9).

## 25. Dezember 2026 – Robuste Netzwerk-Timeouts
M69 wartet auch bei ausbleibender Antwort nicht endlos: der PIT-Zähler wird
ohne Abhängigkeit von Timer-Interrupts abgefragt. Host- und QEMU-Prüfungen
decken unerreichbare Gegenstellen, Wiederherstellung und ausbleibendes DHCP ab.
[27/27 Workflows, Commit](https://github.com/dennishilk/boringos/commit/c37bc7c24bf0c882148e9b669f252dfb0ab5bf61).
DNS-End-to-End, TCP und physisches Ethernet bleiben offen.

## 16. September 2026 – Physische Referenz M68
Dennis bestätigte auf Cthulhu den nativen Desktop mit 1920×1080, Tastatur und
Maus. Das ist eine [historische Referenz](https://github.com/dennishilk/boringos/commit/7a9594508bc02b6a5c8d5d13c2ed5c858c9cb54e),
keine physische Abnahme späterer Commits.
