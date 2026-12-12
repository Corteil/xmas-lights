"""Wi-Fi: join in the background, and keep trying for ever."""
import asyncio

import network

JOINING, NO_WIFI, BAD_PASSWORD, ONLINE = "joining", "no_wifi", "bad_password", "online"


class Net:
    def __init__(self, hostname):
        self.hostname = hostname
        self.status = JOINING
        self.ip = None
        self.joins = 0
        self.wlan = None
        self._again = False

    def rename(self, hostname):
        """Change the .local name. Needs a moment off the network."""
        if hostname != self.hostname:
            self.hostname = hostname
            self._again = True

    def rssi(self):
        try:
            return self.wlan.status("rssi")
        except Exception:
            return None

    def dns(self):
        return self.wlan.ifconfig()[3]

    async def _join(self, ssid, password):
        w = self.wlan
        w.connect(ssid, password)
        for _ in range(100):            # up to 20 s
            await asyncio.sleep_ms(200)
            if w.isconnected():
                return ONLINE
            s = w.status()
            if s == network.STAT_WRONG_PASSWORD:
                return BAD_PASSWORD
            if s < 0:
                return NO_WIFI
        return NO_WIFI

    async def run(self, ssid, password):
        network.country("GB")
        self.wlan = network.WLAN(network.STA_IF)
        wait = 2
        while True:
            self._again = False
            network.hostname(self.hostname)
            self.wlan.active(True)
            self.wlan.config(pm=network.WLAN.PM_NONE)   # power saving gave 3 s delays
            result = await self._join(ssid, password)
            self.status = result
            if result == ONLINE:
                self.ip = self.wlan.ifconfig()[0]
                self.joins += 1
                wait = 2
                print("online", self.ip)
                while self.wlan.isconnected() and not self._again:
                    await asyncio.sleep_ms(1000)
                if self._again:
                    await asyncio.sleep(2)      # let the last messages go out
                print("new name" if self._again else "Wi-Fi lost")
                self.status, self.ip = NO_WIFI, None
            else:
                print("Wi-Fi:", result)
            self.wlan.disconnect()
            self.wlan.active(False)
            await asyncio.sleep(wait)
            wait = min(60, wait * 2)
