"""A pretend AWS IoT: just enough MQTT to test the Alexa link."""
import asyncio

import alexa


class Broker:
    def __init__(self):
        self.kept = {}          # retained messages
        self.clients = {}
        self.log = []
        self.refuse = False

    async def start(self, port=0, host="127.0.0.1", ssl=None):
        self.server = await asyncio.start_server(self.client, host, port, ssl=ssl)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    def stop(self):
        self.server.close()
        for w in self.clients.values():
            w.close()

    async def client(self, r, w):
        old, alexa.MOST = alexa.MOST, 130000
        name = will = None
        try:
            kind, b = await alexa.receive(r)
            assert kind == 0x10 and b[:7] == b"\x00\x04MQTT\x04"
            at, parts = 10, []
            while at < len(b):
                n = b[at] << 8 | b[at + 1]
                parts.append(b[at + 2:at + 2 + n])
                at += 2 + n
            name, will = parts[0].decode(), (parts[1].decode(), parts[2])
            w.write(b"\x20\x02\x00" + (b"\x05" if self.refuse else b"\x00"))
            if self.refuse:
                return
            self.clients[name] = w
            self.log.append(("connect", name))
            while True:
                kind, b = await alexa.receive(r)
                if kind & 0xF0 == 0x30:
                    n = b[0] << 8 | b[1]
                    topic, data = b[2:2 + n].decode(), b[2 + n:]
                    self.log.append((topic, data))
                    if kind & 1:
                        self.kept[topic] = data
                elif kind == 0x82:
                    w.write(b"\x90\x03" + b[:2] + b"\x00")
                elif kind == 0xC0:
                    w.write(b"\xd0\x00")
                elif kind == 0xE0:
                    will = None
                    return
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            alexa.MOST = old
            if will and name in self.clients:
                self.kept[will[0]] = will[1]
            self.clients.pop(name, None)
            w.close()

    def send(self, topic, data):
        for w in self.clients.values():
            w.write(alexa.packet(0x30, alexa.short(topic) + data))
