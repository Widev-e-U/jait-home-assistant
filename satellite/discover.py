#!/usr/bin/env python3
"""Find a freshly powered Jait speaker on the local network.

Looks for ESPHome/Home-Assistant-style mDNS records first, then sweeps the
subnet for the ports a satellite is likely to answer on (SSH, HTTP, ESPHome
API, ESPHome OTA) and prints whatever it finds with an HTTP title when one is
available.

Examples:
  python3 discover.py
  python3 discover.py --subnet 192.168.178.0/24 --timeout 0.4
  python3 discover.py --no-mdns
"""

from __future__ import annotations

import argparse
import concurrent.futures
import ipaddress
import re
import socket
import sys

DEFAULT_PORTS = (22, 80, 443, 6053, 3232, 8080)
MDNS_SERVICES = (
    "_esphomelib._tcp.local.",
    "_http._tcp.local.",
    "_ssh._tcp.local.",
    "_workstation._tcp.local.",
)
TITLE_RE = re.compile(rb"<title>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def local_address() -> str:
    """Return the address of the interface that carries the default route."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("192.0.2.1", 9))  # TEST-NET-1, no packets are sent
            return sock.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def local_subnet() -> str:
    """Guess the /24 the speaker would show up in."""
    address = local_address()
    network = ipaddress.ip_network(f"{address}/24", strict=False)
    return str(network)


def http_title(host: str, port: int, timeout: float) -> str:
    """Fetch a page title, ignoring anything that is not a plain HTTP answer."""
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.sendall(f"GET / HTTP/1.0\r\nHost: {host}\r\nUser-Agent: discover\r\n\r\n".encode())
            data = b""
            while len(data) < 4096:
                chunk = sock.recv(1024)
                if not chunk:
                    break
                data += chunk
    except OSError:
        return ""
    match = TITLE_RE.search(data)
    if not match:
        header = data.split(b"\r\n", 1)[0].decode("latin-1", "replace").strip()
        return header if header else ""
    return " ".join(match.group(1).decode("latin-1", "replace").split())[:60]


def port_open(host: str, port: int, timeout: float) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0


def sweep(subnet: str, ports: tuple[int, ...], timeout: float) -> list[tuple[str, list[int]]]:
    """Return hosts with at least one of the given ports open."""
    hosts = [str(host) for host in ipaddress.ip_network(subnet, strict=False).hosts()]
    jobs = [(host, port) for host in hosts for port in ports]
    open_ports: dict[str, list[int]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=256) as pool:
        futures = {pool.submit(port_open, host, port, timeout): (host, port) for host, port in jobs}
        for future in concurrent.futures.as_completed(futures):
            host, port = futures[future]
            try:
                if future.result():
                    open_ports.setdefault(host, []).append(port)
            except OSError:
                continue
    return sorted((host, sorted(found)) for host, found in open_ports.items())


def browse_mdns(seconds: float) -> list[tuple[str, list[str]]]:
    """Collect mDNS answers for the advertised service types, if zeroconf exists."""
    try:
        from zeroconf import ServiceBrowser, Zeroconf
    except ImportError:
        print("  zeroconf not installed, skipping mDNS (pip install zeroconf)")
        return []

    import time

    seen: dict[str, set[str]] = {}

    class Listener:
        def add_service(self, zc: Zeroconf, kind: str, name: str) -> None:
            info = zc.get_service_info(kind, name, timeout=2000)
            if not info:
                return
            addresses = {socket.inet_ntoa(addr) for addr in info.addresses if len(addr) == 4}
            if addresses:
                seen[name] = addresses

        def update_service(self, zc: Zeroconf, kind: str, name: str) -> None:
            self.add_service(zc, kind, name)

        def remove_service(self, zc: Zeroconf, kind: str, name: str) -> None:
            return None

    zc = Zeroconf()
    browsers = [ServiceBrowser(zc, service, Listener()) for service in MDNS_SERVICES]
    time.sleep(seconds)
    for browser in browsers:
        browser.cancel()
    zc.close()
    return sorted((name, sorted(addrs)) for name, addrs in seen.items())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--subnet", help="subnet to sweep (default: this host's /24)")
    parser.add_argument(
        "--ports",
        default=",".join(str(port) for port in DEFAULT_PORTS),
        help="comma separated ports to probe",
    )
    parser.add_argument("--timeout", type=float, default=0.3, help="per-port timeout")
    parser.add_argument("--mdns", dest="mdns", action="store_true", default=True)
    parser.add_argument("--no-mdns", dest="mdns", action="store_false")
    parser.add_argument("--mdns-seconds", type=float, default=5.0)
    args = parser.parse_args()

    ports = tuple(int(part) for part in args.ports.split(",") if part.strip())
    subnet = args.subnet or local_subnet()
    print(f"local address {local_address()}, sweeping {subnet} on ports {ports}")

    if args.mdns:
        print(f"browsing mDNS for {args.mdns_seconds:.0f}s ...")
        records = browse_mdns(args.mdns_seconds)
        for name, addresses in records:
            print(f"  mdns {name} -> {', '.join(addresses)}")
        if not records:
            print("  no mDNS answers")

    print("sweeping ...")
    hosts = sweep(subnet, ports, args.timeout)
    if not hosts:
        print("  nothing answered")
        return 1
    for host, found in hosts:
        detail = ""
        if 80 in found:
            detail = http_title(host, 80, args.timeout)
        elif 443 in found:
            detail = "https, no plain title"
        print(f"  {host:15} ports {found} {detail}".rstrip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
