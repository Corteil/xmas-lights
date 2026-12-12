"""The time from the internet, without ever holding up the lights.

MicroPython's own look-up stops everything until it is answered, so this asks
the DNS and time servers itself.
"""
import asyncio
import os
import socket

HOST = "pool.ntp.org"
EVERY = 6 * 3600


async def _ask(address, data, want):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setblocking(False)
    try:
        s.sendto(data, address)
        for _ in range(100):            # 2 s
            await asyncio.sleep_ms(20)
            try:
                got = s.recvfrom(512)[0]
            except OSError:
                continue
            if want(got):
                return got
    except OSError:
        pass
    finally:
        s.close()
    return None


def question(number, host):
    name = b"".join(bytes([len(p)]) + p.encode() for p in host.split("."))
    return number + b"\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00" + name + b"\x00\x00\x01\x00\x01"


def answers(data):
    """The addresses in a DNS answer."""
    out, i = [], 12
    try:
        while data[i]:
            i += data[i] + 1
        i += 5
        for _ in range(data[6] << 8 | data[7]):
            while data[i] and data[i] < 192:
                i += data[i] + 1
            i += 2 if data[i] else 1
            kind, size = data[i] << 8 | data[i + 1], data[i + 8] << 8 | data[i + 9]
            if kind == 1 and size == 4:
                out.append(".".join(str(b) for b in data[i + 10:i + 14]))
            i += 10 + size
    except IndexError:
        pass
    return out


def seconds(data):
    """Seconds since 1970 from a time server's answer, or None if it is no good."""
    if len(data) < 48 or data[0] & 7 != 4 or not 1 <= data[1] <= 15:
        return None
    t = int.from_bytes(data[40:44], "big") - 2208988800
    return t if t > 1767225600 else None        # 2026, so certainly wrong before


async def lookup(dns, host):
    """Addresses of a host. The built-in way would stop the lights meanwhile."""
    number = os.urandom(2)
    data = await _ask((dns, 53), question(number, host), lambda d: d[:2] == number)
    return answers(data) if data else []


async def fetch(dns):
    for ip in (await lookup(dns, HOST))[:3]:
        data = await _ask((ip, 123), b"\x23" + bytes(47), lambda d: seconds(d) is not None)
        if data:
            return seconds(data)
    return None


async def run(app):
    while True:
        wait = 5
        if app.net.status == "online":
            t = await fetch(app.net.dns())
            if t:
                app.set_utc(t, 0)
                wait = EVERY
            else:
                wait = 60
        await asyncio.sleep(wait)
