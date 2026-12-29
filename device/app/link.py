"""Small JSON messages between boards over UDP, with answers and retries."""
import asyncio
import json
import os

PORT = 50505
EVERYONE = ("255.255.255.255", PORT)
TRIES = 6
WAIT = 0.25         # seconds before asking again


def open_socket():
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_BROADCAST", 0x20), 1)
    s.bind(("0.0.0.0", PORT))
    s.setblocking(False)
    return s


class Link:
    """on_message(message, address) may return a dict, sent back as the answer."""

    def __init__(self, sock, on_message):
        self.sock = sock
        self.on_message = on_message
        self.waiting = {}
        self.number = 0
        self.start = int.from_bytes(os.urandom(3), "big")    # differs after a restart
        self.latest = {}        # address -> (its start, newest number taken)
        self.mark = b""         # put in front of all we send, and wanted on all we take: see use()

    def use(self, name):
        """Only talk to boards in this set of lights. Several sets, each with a
        server, can then share a Wi-Fi. "" is the usual set, with no mark, which
        is what boards from before there were sets are in. A marked message is
        not JSON to them, so they leave it alone."""
        self.mark = name.encode() + b"\n" if name else b""

    def send(self, address, message):
        try:
            self.sock.sendto(self.mark + json.dumps(message).encode(), address)
        except OSError:
            pass            # no Wi-Fi just now: whoever asked will try again

    async def ask(self, address, message):
        """Send until answered. None if there is no answer."""
        self.number = number = (self.number + 1) & 0xFFFFFF
        message["n"] = number
        message["s"] = self.start
        answer = asyncio.Event()
        self.waiting[number] = [answer, None]
        try:
            for _ in range(TRIES):
                self.send(address, message)
                try:
                    await asyncio.wait_for(answer.wait(), WAIT)
                    return self.waiting[number][1]
                except asyncio.TimeoutError:
                    pass
            return None
        finally:
            del self.waiting[number]

    def mine(self, data):
        """Is this from our set of lights?"""
        return data.startswith(self.mark or b"{")

    def take(self, data, address):
        if not self.mine(data):
            return
        try:
            m = json.loads(data[len(self.mark):].decode())
            kind = m["t"]
        except (ValueError, KeyError, TypeError):
            return
        if kind == "answer":
            w = self.waiting.get(m.get("n"))
            if w:
                w[1] = m
                w[0].set()
            return
        if "n" in m:
            # A late repeat of an old change must not undo a newer one.
            start, newest = self.latest.get(address, (None, 0))
            if m.get("s") == start and m["n"] < newest:
                return
            if len(self.latest) > 8:
                self.latest = {}
            self.latest[address] = (m.get("s"), m["n"])
        try:
            answer = self.on_message(m, address)
        except Exception as e:      # a strange message must not stop the board
            print("link", repr(e))
            return
        if answer is not None and "n" in m:
            answer["t"] = "answer"
            answer["n"] = m["n"]
            self.send(address, answer)

    async def run(self):
        while True:
            for _ in range(8):
                try:
                    data, address = self.sock.recvfrom(1472)
                except OSError:
                    break
                self.take(data, address)
            await asyncio.sleep_ms(10)
