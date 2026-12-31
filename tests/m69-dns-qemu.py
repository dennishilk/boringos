#!/usr/bin/env python3
"""Rootless offline M69 acceptance over actual QEMU E1000 Ethernet frames."""
import ipaddress
import json
import os
from pathlib import Path
import re
import select
import socket
import struct
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build/m69-dns-acceptance"
ISO = ROOT / "build/boringos.iso"
BROADCAST = b"\xff" * 6
ZERO = b"\0" * 4
IP_BROADCAST = b"\xff" * 4
LEASE = ipaddress.IPv4Address("192.0.2.15").packed
SERVER = ipaddress.IPv4Address("192.0.2.1").packed
DNS = ipaddress.IPv4Address("192.0.2.53").packed
ECHO = ipaddress.IPv4Address("192.0.2.80").packed
SILENT = ipaddress.IPv4Address("192.0.2.81").packed
MASK = ipaddress.IPv4Address("255.255.255.0").packed
MACS = {ip: b"\x02\x00\x00\x00\x00" + ip[-1:] for ip in (SERVER, DNS, ECHO, SILENT)}
PROMPT = re.compile(rb"boring@boringos:/[^$\n]*\$ ")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def ipstr(ip):
    return str(ipaddress.IPv4Address(ip))


def checksum(data):
    if len(data) % 2:
        data += b"\0"
    total = sum(struct.unpack("!%dH" % (len(data) // 2), data))
    while total >> 16:
        total = (total & 0xffff) + (total >> 16)
    return (~total) & 0xffff


def ipv4(src, dst, proto, payload):
    h = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(payload), 1, 0,
                    64, proto, 0, src, dst)
    return h[:10] + struct.pack("!H", checksum(h)) + h[12:] + payload


def udp(src, dst, sport, dport, data):
    length = 8 + len(data)
    h = struct.pack("!HHHH", sport, dport, length, 0)
    check = checksum(src + dst + struct.pack("!BBH", 0, 17, length) + h + data)
    return h[:6] + struct.pack("!H", check or 0xffff) + data


def dhcp_options(data):
    opts = {}
    i = 0
    while i < len(data):
        code = data[i]
        i += 1
        if code == 255:
            return opts
        if code == 0:
            continue
        require(i < len(data), "truncated DHCP option")
        size = data[i]
        i += 1
        require(i + size <= len(data), "truncated DHCP option data")
        opts[code] = data[i:i+size]
        i += size
    raise RuntimeError("DHCP end option missing")


def dns_question(data):
    require(len(data) >= 17, "short DNS question")
    ident, flags, qd, an, ns, ar = struct.unpack_from("!6H", data)
    require(flags == 0x0100 and (qd, an, ns, ar) == (1, 0, 0, 0), "unexpected DNS query header")
    i = 12
    labels = []
    while i < len(data) and data[i]:
        size = data[i]
        i += 1
        require(size <= 63 and i + size <= len(data), "bad DNS query name")
        labels.append(data[i:i+size].decode("ascii"))
        i += size
    require(i + 5 == len(data) and data[i:] == b"\0\0\x01\0\x01",
            "expected one A/IN question")
    return ident, ".".join(labels), data[12:]


class Peer:
    def __init__(self, link):
        self.link = link
        self.buffer = bytearray()
        self.events = []
        self.mac = None
        self.xid = None
        self.app_ports = []
        self.desc_ports = {}
        self.pending_ping = None
        self.pending_sync = None

    def record(self, kind, **fields):
        self.events.append(dict(kind=kind, **fields))

    def send(self, dst, src, ethertype, payload):
        frame = dst + src + struct.pack("!H", ethertype) + payload
        frame = frame.ljust(60, b"\0")
        self.link.sendall(struct.pack("!I", len(frame)) + frame)

    def send_ip(self, src, dst, proto, payload, broadcast=False):
        self.send(BROADCAST if broadcast else self.mac, MACS[src], 0x0800,
                  ipv4(src, dst, proto, payload))

    def dhcp(self, src, dst, sport, dport, data, mac):
        require((src, dst, sport, dport) == (ZERO, IP_BROADCAST, 68, 67),
                "not a broadcast DHCP request")
        require(len(data) >= 300 and data[:3] == b"\x01\x01\x06" and
                data[236:240] == b"\x63\x82\x53\x63" and data[28:34] == mac,
                "invalid guest BOOTP")
        xid = data[4:8]
        opts = dhcp_options(data[240:])
        msg = opts[53]
        if msg == b"\x01":
            self.mac, self.xid = mac, xid
            mtype = 2
            self.record("dhcp-discover", xid=xid.hex(), mac=mac.hex())
        elif msg == b"\x03":
            require(xid == self.xid and mac == self.mac and opts[50] == LEASE
                    and opts[54] == SERVER, "DHCP request not matching offer")
            mtype = 5
            self.record("dhcp-request", xid=xid.hex(), requested=ipstr(LEASE), server=ipstr(SERVER))
        else:
            raise RuntimeError("unexpected DHCP message")
        answer = bytearray(240)
        answer[:3] = b"\x02\x01\x06"
        answer[4:8] = xid
        answer[10:12] = data[10:12]
        answer[16:20] = LEASE
        answer[20:24] = SERVER
        answer[28:34] = mac
        answer[236:240] = b"\x63\x82\x53\x63"
        answer += (bytes((53, 1, mtype, 54, 4)) + SERVER + bytes((1, 4)) + MASK
                   + bytes((3, 4)) + SERVER + bytes((6, 4)) + DNS
                   + bytes((51, 4)) + struct.pack("!I", 3600) + b"\xff")
        answer = answer.ljust(300, b"\0")
        self.send_ip(SERVER, IP_BROADCAST, 17, udp(SERVER, IP_BROADCAST, 67, 68, answer),
                     broadcast=True)
        self.record("dhcp-offer" if mtype == 2 else "dhcp-ack", address=ipstr(LEASE), dns=ipstr(DNS))

    def dns(self, src, dst, sport, data):
        require(src == LEASE and dst == DNS and sport >= 49152, "DNS request not using DHCP resolver")
        ident, name, question = dns_question(data)
        if self.pending_ping is not None:
            self.descriptor_reply("during-dns", self.pending_ping, b"PING")
            self.pending_ping = None
        self.record("dns-query", name=name, destination=ipstr(dst), port=53, id=ident)
        if name == "silent.boring.test":
            return
        require(name in ("echo.boring.test", "alias.boring.test", "badid.boring.test",
                         "wrong.boring.test", "badowner.boring.test"), "unexpected DNS name")
        reply_id = (ident ^ 1) if name == "badid.boring.test" else ident
        if name == "wrong.boring.test":
            # Same transaction and resolver, but unrelated question/answer.
            question = b"\x05other\x06boring\x04test\0\0\x01\0\x01"
        owner = b"\xc0\x0c"
        other = b"\x06target\x06boring\x04test\0"
        if name in ("badowner.boring.test", "alias.boring.test"):
            owner = other
        records = owner + struct.pack("!HHIH", 1, 1, 60, 4) + ECHO
        if name == "alias.boring.test":
            # Real out-of-order compressed CNAME target pointing at A owner.
            target_offset = 12 + len(question)
            records += (b"\xc0\x0c" + struct.pack("!HHIH", 5, 1, 60, 2)
                        + struct.pack("!H", 0xc000 | target_offset))
        response = struct.pack("!6H", reply_id, 0x8180, 1,
                               2 if name == "alias.boring.test" else 1, 0, 0) + question + records
        self.send_ip(DNS, LEASE, 17, udp(DNS, LEASE, 53, sport, response))
        self.record("dns-response", name=name, id=reply_id, answer=ipstr(ECHO),
                    matching_question=name != "wrong.boring.test",
                    matching_owner=name != "badowner.boring.test",
                    cname=name == "alias.boring.test")

    def descriptor_reply(self, label, dest_port, data):
        self.send_ip(ECHO, LEASE, 17, udp(ECHO, LEASE, 9000, dest_port, data))
        self.record("descriptor-reply", label=label, destination_port=dest_port,
                    source_port=9000, payload=data.hex())

    def descriptor_udp(self, src, dst, sport, dport, data, dstmac):
        require(src == LEASE and dst == ECHO and dstmac == MACS[ECHO] and
                16384 <= sport < 32768 and dport == 9000, "descriptor tuple mismatch")
        self.record("descriptor-request", source_port=sport, port=dport, payload=data.hex())
        if data == b"pair-a":
            self.desc_ports["a"] = sport
        elif data == b"pair-b":
            require(sport != self.desc_ports["a"], "descriptor local port collision")
            self.desc_ports["b"] = sport
            self.descriptor_reply("B-first", sport, b"B")
            self.descriptor_reply("A-second", self.desc_ports["a"], b"A")
        elif data == b"ping-hold":
            require(sport == self.desc_ports["a"], "A port changed")
            self.pending_ping = sport
        elif data == b"sync-hold":
            require(sport == self.desc_ports["b"], "B port changed")
            self.pending_sync = sport
        elif data == b"hostile":
            # Inject wrong tuple, checksum and fragmented packets before valid data.
            for label, srcip, source, dest, damage, frag in [
                ("wrong-ip", SILENT, 9000, sport, False, False),
                ("wrong-port", ECHO, 9001, sport, False, False),
                ("wrong-dest", ECHO, 9000, 32767, False, False),
                ("bad-checksum", ECHO, 9000, sport, True, False),
                ("fragment", ECHO, 9000, sport, False, True)]:
                datagram = udp(srcip, LEASE, source, dest, b"BAD")
                if damage:
                    check = struct.unpack_from("!H", datagram, 6)[0] ^ 0x8000 or 1
                    datagram = datagram[:6] + struct.pack("!H", check) + datagram[8:]
                packet = ipv4(srcip, LEASE, 17, datagram)
                if frag:
                    h = packet[:6] + b"\x20\x00" + packet[8:10] + b"\0\0" + packet[12:20]
                    packet = h[:10] + struct.pack("!H", checksum(h)) + h[12:] + datagram
                self.send(self.mac, MACS[srcip], 0x0800, packet)
                self.record("descriptor-hostile", label=label, destination_port=dest)
            self.descriptor_reply("max", sport, bytes(i % 256 for i in range(1472)))
        elif data == b"burst":
            for i in range(5):
                self.descriptor_reply("burst-" + str(i), sport, bytes([i]))
        elif data == b"":
            self.descriptor_reply("zero", sport, b"")
        elif data == b"reopen":
            require(sport not in self.desc_ports.values(), "reopened port reused")
            self.descriptor_reply("closed-old", self.desc_ports["a"], b"BAD")
            self.descriptor_reply("new", sport, b"NEW")
        else:
            raise RuntimeError("unexpected descriptor payload")

    def application_udp(self, src, dst, sport, dport, data, dstmac):
        if 16384 <= sport < 32768:
            return self.descriptor_udp(src, dst, sport, dport, data, dstmac)
        require(src == LEASE and dst == ECHO and dstmac == MACS[ECHO] and
                32768 <= sport < 49152 and dport == 9000,
                "unexpected application UDP tuple")
        require(sport not in self.app_ports, "application port reused")
        self.app_ports.append(sport)
        self.record("app-udp-request", source_port=sport, port=dport, payload=data.hex())
        def reply(label, body, source=ECHO, source_port=9000, dest_port=sport,
                  bad_checksum=False, fragment=False):
            datagram = udp(source, LEASE, source_port, dest_port, body)
            if bad_checksum:
                correct = struct.unpack_from("!H", datagram, 6)[0]
                damaged = correct ^ 0x8000 or 1
                datagram = datagram[:6] + struct.pack("!H", damaged) + datagram[8:]
            packet = ipv4(source, LEASE, 17, datagram)
            if fragment:
                header = packet[:6] + b"\x20\x00" + packet[8:10] + b"\0\0" + packet[12:20]
                packet = header[:10] + struct.pack("!H", checksum(header)) + header[12:] + datagram
            self.send(self.mac, MACS[source], 0x0800, packet)
            self.record("app-udp-reply", label=label, destination_port=dest_port,
                        source=ipstr(source), source_port=source_port, payload=body.hex())

        if data == b"silence":
            return
        if data == b"check":
            reply("wrong-ip", b"BAD", source=SILENT)
            reply("wrong-source-port", b"BAD", source_port=9001)
            reply("wrong-dest-port", b"BAD", dest_port=sport ^ 1)
            reply("bad-checksum", b"BAD", bad_checksum=True)
            reply("fragment", b"BAD", fragment=True)
            reply("valid", b"\x00\x1b\xffOK")
        elif data == b"":
            reply("zero", b"")
        elif data == b"max":
            reply("max", bytes(i % 256 for i in range(1472)))
        elif data == b"short":
            reply("oversize", b"12345")
        elif data == b"sync-probe":
            require(self.pending_sync is not None and sport != self.pending_sync,
                    "sync/descriptor port collision")
            self.descriptor_reply("during-sync", self.pending_sync, b"SOCKET")
            self.pending_sync = None
            reply("sync-valid", b"SYNC")
        elif data == b"recovered":
            require(len(self.app_ports) >= 2, "missing previous transaction")
            reply("stale", b"BAD", dest_port=self.app_ports[-2])
            reply("valid", b"OK")
        else:
            raise RuntimeError("unexpected application UDP payload")

    def frame(self, frame):
        require(14 <= len(frame) <= 1518, "invalid Ethernet frame")
        dstmac, srcmac = frame[:6], frame[6:12]
        etype = struct.unpack_from("!H", frame, 12)[0]
        if etype == 0x0806:
            a = frame[14:]
            require(len(a) >= 28 and a[:8] == b"\0\x01\x08\0\x06\x04\0\x01",
                    "unexpected ARP payload")
            sender, sender_ip, target = a[8:14], a[14:18], a[24:28]
            require(sender == srcmac and sender_ip == LEASE and target in MACS,
                    "unexpected guest ARP")
            self.record("arp-request", target=ipstr(target))
            payload = struct.pack("!HHBBH", 1, 0x0800, 6, 4, 2) + MACS[target] + target + sender + sender_ip
            self.send(sender, MACS[target], 0x0806, payload)
            self.record("arp-reply", target=ipstr(target))
        elif etype == 0x0800:
            ip = frame[14:]
            require(len(ip) >= 20 and ip[0] == 0x45 and checksum(ip[:20]) == 0,
                    "invalid guest IPv4 header")
            length = struct.unpack_from("!H", ip, 2)[0]
            require(20 <= length <= len(ip), "IPv4 length invalid")
            src, dst, proto = ip[12:16], ip[16:20], ip[9]
            payload = ip[20:length]
            if proto == 17:
                require(len(payload) >= 8, "short UDP")
                sport, dport, udplen, check = struct.unpack_from("!HHHH", payload)
                require(udplen == len(payload) and (not check or checksum(
                    src + dst + struct.pack("!BBH", 0, 17, udplen) + payload) == 0), "bad guest UDP")
                if dport == 67:
                    self.dhcp(src, dst, sport, dport, payload[8:], srcmac)
                elif dport == 53:
                    require(dstmac == MACS[DNS], "DNS not using resolver ARP MAC")
                    self.dns(src, dst, sport, payload[8:])
                elif dport == 9000:
                    self.application_udp(src, dst, sport, dport, payload[8:], dstmac)
                else:
                    raise RuntimeError("unexpected UDP port")
            elif proto == 1:
                require(src == LEASE and dst in (ECHO, SILENT) and dstmac == MACS[dst]
                        and len(payload) == 64 and payload[:2] == b"\x08\0"
                        and checksum(payload) == 0, "bad guest ICMP request")
                seq = struct.unpack_from("!H", payload, 6)[0]
                self.record("icmp-request", destination=ipstr(dst), sequence=seq)
                if dst == ECHO:
                    answer = b"\0\0\0\0" + payload[4:]
                    answer = answer[:2] + struct.pack("!H", checksum(answer)) + answer[4:]
                    self.send_ip(dst, src, 1, answer)
                    self.record("icmp-reply", destination=ipstr(dst), sequence=seq)
            else:
                raise RuntimeError("unexpected IP protocol")
        else:
            raise RuntimeError(f"unexpected ethertype {etype:#x}")

    def receive(self):
        data = self.link.recv(65536)
        require(data, "QEMU network socket closed")
        self.buffer.extend(data)
        while len(self.buffer) >= 4:
            size = struct.unpack_from("!I", self.buffer)[0]
            require(14 <= size <= 1518, f"invalid QEMU stream frame length {size}")
            if len(self.buffer) < size + 4:
                break
            frame = bytes(self.buffer[4:4+size])
            del self.buffer[:4+size]
            self.frame(frame)


def main():
    require(ISO.is_file(), "build M69 shell ISO first (make TEST_MODE=m69-network)")
    OUT.mkdir(parents=True, exist_ok=True)
    left, right = socket.socketpair()
    serial = bytearray()
    peer = Peer(left)
    proofs = []
    start_args = [os.environ.get("QEMU", "qemu-system-x86_64"),
                  "-M", "q35", "-cpu", os.environ.get("QEMU_CPU", "qemu64,apic=off"),
                  "-m", "128M", "-cdrom", str(ISO), "-boot", "d", "-display", "none",
                  "-serial", "stdio", "-monitor", "none",
                  "-netdev", f"socket,id=fixture,fd={right.fileno()}",
                  "-device", "e1000,netdev=fixture", "-no-reboot", "-no-shutdown"]
    try:
        with (OUT / "qemu.log").open("wb") as error:
            vm = subprocess.Popen(start_args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=error, bufsize=0, pass_fds=(right.fileno(),))
            right.close()

            def pump_until(count, timeout, descriptor_after=None):
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    if (len(list(PROMPT.finditer(serial))) >= count and
                        (descriptor_after is None or any(e["kind"] == "descriptor-request"
                          for e in peer.events[descriptor_after:]))):
                        return
                    require(vm.poll() is None, "QEMU exited while waiting for shell")
                    for fd in select.select([vm.stdout, left], [], [], 0.05)[0]:
                        if fd is left:
                            peer.receive()
                        else:
                            chunk = os.read(vm.stdout.fileno(), 4096)
                            require(chunk, "serial closed")
                            serial.extend(chunk.replace(b"\r", b""))
                            require(not re.search(rb"Fatal exception: controlled halt|BoringKernel syscall fatal|triple fault",
                                                  serial, re.I), "guest kernel failure")
                raise RuntimeError(f"timeout awaiting prompt {count}")

            def command(text, timeout=20):
                before = len(peer.events)
                existing = list(PROMPT.finditer(serial))
                begin = existing[-1].end()
                start = time.monotonic()
                vm.stdin.write(text.encode("ascii") + b"\n")
                vm.stdin.flush()
                pump_until(len(existing) + 1, timeout, before if text.startswith("udps send ") else None)
                elapsed = round((time.monotonic() - start) * 1000)
                end = list(PROMPT.finditer(serial))[-1].start()
                result = serial[begin:end].decode(errors="replace")
                events = peer.events[before:]
                proofs.append({"command": text, "elapsed_ms": elapsed,
                               "serial": result, "events": events})
                return result, events, elapsed

            def events_of(events, kind):
                return [e for e in events if e["kind"] == kind]

            def positive(host):
                result, events, elapsed = command("ping " + host)
                require(f"PING {host} (192.0.2.80) from 192.0.2.15" in result
                        and "4 packets transmitted, 4 received, 0% packet loss" in result,
                        "hostname ping output missing")
                require(all(re.search(rf"^64 bytes from 192\.0\.2\.80: seq={i} time=[0-9]+ ms$", result,
                                       re.MULTILINE) for i in range(1, 5)), "missing shell reply sequence")
                require([e["name"] for e in events_of(events, "dns-query")] == [host],
                        "no matching DNS request")
                require([e["sequence"] for e in events_of(events, "icmp-request")] == [1,2,3,4]
                        and [e["sequence"] for e in events_of(events, "icmp-reply")] == [1,2,3,4],
                        "peer did not observe four completed ICMP exchanges")
                return events, elapsed

            try:
                pump_until(1, 40)
                events, elapsed = positive("echo.boring.test")
                require([e["kind"] for e in events if e["kind"].startswith("dhcp-")]
                        == ["dhcp-discover", "dhcp-offer", "dhcp-request", "dhcp-ack"],
                        "missing exact DHCP handshake")
                require([e["target"] for e in events_of(events, "arp-reply")] == ["192.0.2.53", "192.0.2.80"],
                        "missing actual resolver/echo ARP")
                print(f"DNS A lookup via leased resolver + four ICMP replies: PASS ({elapsed} ms)", flush=True)

                alias_events, elapsed = positive("alias.boring.test")
                require(events_of(alias_events, "dns-response")[0]["cname"],
                        "CNAME fixture not exercised")
                print(f"Bounded out-of-order CNAME + A lookup: PASS ({elapsed} ms)", flush=True)

                for host in ("silent.boring.test", "badid.boring.test",
                             "wrong.boring.test", "badowner.boring.test"):
                    result, events, elapsed = command("ping " + host)
                    require(f"ping: cannot resolve {host}" in result
                            and 2100 <= elapsed < 15000, f"DNS rejection/deadline failed for {host}: {result}")
                    require([e["name"] for e in events_of(events, "dns-query")] == [host]
                            and not events_of(events, "icmp-request"), "DNS failure did not stop before ICMP")
                    expected_responses = 0 if host.startswith("silent.") else 1
                    require(len(events_of(events, "dns-response")) == expected_responses,
                            "DNS negative fixture was not exercised")
                    print(f"{host}: bounded DNS failure and no echo: PASS ({elapsed} ms)", flush=True)
                    positive("echo.boring.test")

                result, events, elapsed = command("ping 192.0.2.81", 25)
                require("PING 192.0.2.81 (192.0.2.81) from 192.0.2.15" in result
                        and "4 packets transmitted, 0 received, 100% packet loss" in result
                        and all(f"Request timeout for seq {i}" in result for i in range(1,5))
                        and 5000 <= elapsed < 20000, f"ICMP silence failure: {result}")
                require([e["target"] for e in events_of(events, "arp-reply")] == ["192.0.2.81"]
                        and [e["sequence"] for e in events_of(events, "icmp-request")] == [1,2,3,4]
                        and not events_of(events, "icmp-reply"), "ICMP silence fixture was not exercised")
                print(f"ARP answered, four ICMP requests unanswered: PASS ({elapsed} ms)", flush=True)
                positive("echo.boring.test")
                result, _, _ = command("echo m69-dns-shell-recovered")
                require(re.search(r"^m69-dns-shell-recovered$", result, re.MULTILINE), "shell did not recover")
                print("Same guest recovered after every failure: PASS", flush=True)

                def exchange(text, expected, labels, timeout=False):
                    result, events, elapsed = command(text)
                    require(expected in result, f"UDP guest result mismatch: {result}")
                    requests = events_of(events, "app-udp-request")
                    require(len(requests) == 1, "expected exactly one guest UDP datagram")
                    require([e["label"] for e in events_of(events, "app-udp-reply")] == labels,
                            "UDP fixture mismatch")
                    if timeout:
                        require(2100 <= elapsed < 15000, "UDP deadline mismatch")
                    return events, elapsed

                events, elapsed = exchange("udp echo.boring.test 9000 5 check",
                        "UDP reply 5 bytes (hex): 00 1B FF 4F 4B",
                        ["wrong-ip", "wrong-source-port", "wrong-dest-port", "bad-checksum",
                         "fragment", "valid"])
                require([e["name"] for e in events_of(events, "dns-query")] == ["echo.boring.test"],
                        "UDP hostname did not resolve")
                print(f"Native UDP binary reply after five rejected packets: PASS ({elapsed} ms)", flush=True)
                exchange("udp 192.0.2.80 9000 0", "UDP reply 0 bytes (hex):", ["zero"])
                exchange("udp 192.0.2.80 9000 1472 max",
                         "UDP reply 1472 bytes (hex):" + "".join(f" {i % 256:02X}" for i in range(1472)),
                         ["max"])
                exchange("udp 192.0.2.80 9000 2 short", "udp: response too large", ["oversize"])
                _, elapsed = exchange("udp 192.0.2.80 9000 8 silence",
                        "udp: response timeout", [], timeout=True)
                print(f"Zero-length, MTU-limit, short buffer and bounded silent UDP: PASS ({elapsed} ms)", flush=True)
                exchange("udp 192.0.2.80 9000 8 recovered",
                        "UDP reply 2 bytes (hex): 4F 4B", ["stale", "valid"])
                result, events, _ = command("udp 192.0.2.255 9000 8 check")
                require("udp: exchange failed" in result and not events_of(events, "app-udp-request"),
                        "directed broadcast was not rejected")
                positive("echo.boring.test")
                print("UDP recovery, stale-port isolation and DNS/ICMP regression: PASS", flush=True)

                def expect(text, expected, timeout=20):
                    result, events, elapsed = command(text, timeout)
                    require(expected in result, f"descriptor output mismatch for {text}: {result}")
                    return events, elapsed

                expect("udps open echo.boring.test 9000", "UDP descriptor 3")
                expect("udps open 192.0.2.80 9000", "UDP descriptor 4")
                expect("udps send 3 pair-a", "UDP sent 6 bytes")
                events, _ = expect("udps send 4 pair-b", "UDP sent 6 bytes")
                require([e["label"] for e in events_of(events, "descriptor-reply")] ==
                        ["B-first", "A-second"], "B-before-A fixture not exercised")
                expect("udps recv 3 1", "UDP received 1 bytes (hex): 41")
                expect("udps recv 4 1", "UDP received 1 bytes (hex): 42")
                expect("udps send 3 ping-hold", "UDP sent 9 bytes")
                events, _ = positive("echo.boring.test")
                require([e["label"] for e in events_of(events, "descriptor-reply")] == ["during-dns"],
                        "missing pending descriptor reply during DNS")
                expect("udps check-buffer 3", "UDP invalid output rejected")
                expect("udps recv 3 2", "udps: message too large")
                expect("udps recv 3 4", "UDP received 4 bytes (hex): 50 49 4E 47")
                expect("udps send 4 sync-hold", "UDP sent 9 bytes")
                events, _ = exchange("udp 192.0.2.80 9000 4 sync-probe",
                                     "UDP reply 4 bytes (hex): 53 59 4E 43", ["sync-valid"])
                require([e["label"] for e in events_of(events, "descriptor-reply")] ==
                        ["during-sync"], "missing pending descriptor during sync")
                expect("udps recv 4 6", "UDP received 6 bytes (hex): 53 4F 43 4B 45 54")
                events, _ = expect("udps send 3 hostile", "UDP sent 7 bytes")
                require([e["label"] for e in events_of(events, "descriptor-hostile")] ==
                        ["wrong-ip", "wrong-port", "wrong-dest", "bad-checksum", "fragment"],
                        "missing hostile descriptor fixtures")
                expect("udps recv 3 1472", "UDP received 1472 bytes (hex):" +
                       "".join(f" {i % 256:02X}" for i in range(1472)))
                expect("udps send 3 burst", "UDP sent 5 bytes")
                positive("echo.boring.test")  # drains five frames into a four-record queue
                for i in range(4):
                    expect("udps recv 3 1", f"UDP received 1 bytes (hex): {i:02X}")
                _, elapsed = expect("udps recv 3 1", "udps: response timeout")
                require(2100 <= elapsed < 15000, "drop-newest or timeout failed")
                expect("udps send 4", "UDP sent 0 bytes")
                expect("udps recv 4 0", "UDP received 0 bytes (hex):")
                expect("udps close 3", "UDP descriptor closed")
                expect("udps recv 3 3", "udps: operation failed")
                expect("udps open 192.0.2.80 9000", "UDP descriptor 3")
                expect("udps send 3 reopen", "UDP sent 6 bytes")
                expect("udps recv 3 3", "UDP received 3 bytes (hex): 4E 45 57")
                expect("udps close 3", "UDP descriptor closed")
                expect("udps close 4", "UDP descriptor closed")
                positive("echo.boring.test")
                print("Independent descriptors: B-before-A, DNS/sync interleaving, FIFO, overflow, close/reopen and recovery: PASS", flush=True)
                # Prove actual process teardown, not only explicit close or a host mock.
                for fd in range(3, 11):
                    expect("udps open 192.0.2.80 9000", f"UDP descriptor {fd}")
                expect("udps open 192.0.2.80 9000", "udps: operation failed")
                expect("exit", "boring-init: shell exited with status 0; respawning")
                expect("udps recv 3 1", "udps: operation failed")
                for fd in range(3, 11):
                    expect("udps open 192.0.2.80 9000", f"UDP descriptor {fd}")
                expect("udps open 192.0.2.80 9000", "udps: operation failed")
                for fd in range(3, 11):
                    expect(f"udps close {fd}", "UDP descriptor closed")
                positive("echo.boring.test")
                print("All eight endpoints reclaimed after actual Ring-3 shell exit and respawn: PASS", flush=True)
            finally:
                (OUT / "serial.log").write_bytes(serial)
                (OUT / "peer-events.json").write_text(json.dumps(peer.events, indent=2) + "\n")
                (OUT / "commands.json").write_text(json.dumps(proofs, indent=2) + "\n")
                if vm.poll() is None:
                    vm.terminate()
                    try:
                        vm.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        vm.kill()
                        vm.wait()
    finally:
        left.close()
        right.close()


if __name__ == "__main__":
    main()
