#!/usr/bin/env python3
"""Run the real app in a browser, with pictures of the LED strings. No boards needed.

  simulate.py                      then open http://localhost:8080
  simulate.py --boards 7 --lan     let a phone on the network open it too
  simulate.py --at "2026-12-24 15:30" --fast 60     to watch schedules run

Settings are kept in temporary folders and forgotten at the end.
"""
import argparse
import asyncio
import datetime
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests", "shim"))
import pretend  # noqa: E402
import api  # noqa: E402
import cheer  # noqa: E402
import web  # noqa: E402

NAMES = ("Window", "Tree", "Stairs", "Porch", "Fireplace", "Hall", "Landing")
COUNTS = (66, 303, 50, 66, 50, 66, 66)
TYPES = ("stars", "dots", "dots", "stars", "dots", "stars", "stars")
STRIP = """<div id="sim" style="max-width:980px;margin:16px auto 0;padding:0 16px;display:grid;gap:8px"></div><script>
(()=>{const box=document.getElementById('sim'),all={};
async function go(){try{for(const b of await(await fetch('/sim/frame')).json()){
let e=all[b.id];if(!e){e=all[b.id]=document.createElement('div');e.innerHTML='<div style="color:#9db0a5;font:13px system-ui,sans-serif;margin-bottom:3px"></div><canvas style="width:100%;background:#050706;border-radius:8px;display:block"></canvas>';box.append(e)}
e.firstChild.textContent=(b.name||b.id)+(b.role==='server'?' (server)':'');
const c=e.lastChild,x=c.getContext('2d'),s=b.leds,n=s.length/6,w=c.clientWidth,g=Math.max(9,Math.min(22,(w-12)/Math.min(n,66))),per=Math.floor((w-12)/g),rows=Math.ceil(n/per),r=devicePixelRatio||1,h=rows*g+10;
if(c.width!==Math.round(w*r)||c.height!==Math.round(h*r)){c.width=Math.round(w*r);c.height=Math.round(h*r);c.style.height=h+'px'}
x.setTransform(r,0,0,r,0,0);x.clearRect(0,0,w,h);
for(let i=0;i<n;i++){const X=6+(i%per+.5)*g,Y=5+(Math.floor(i/per)+.5)*g;x.fillStyle='#'+s.substr(i*6,6);x.globalAlpha=.25;x.beginPath();x.arc(X,Y,g*.48,0,7);x.fill();x.globalAlpha=1;x.beginPath();x.arc(X,Y,g*.3,0,7);x.fill()}}}catch(e){}
setTimeout(go,60)}go()})()</script>"""


async def main(o):
    net = pretend.Network(delay=0.02)
    real = time.time()
    begin = datetime.datetime.fromisoformat(o.at).timestamp() if o.at else real
    boards = []
    for k in range(o.boards):
        name = NAMES[k] if k < len(NAMES) else "Board %d" % (k + 1)
        b = pretend.Board(net, k + 1, ip="localhost:%d" % (o.port + k),
                          name="Simulated" if o.boards == 1 else name,
                          leds=o.leds or COUNTS[k % len(COUNTS)],
                          string=TYPES[k % 7], spacing_mm=150 if TYPES[k % 7] == "stars" else 100,
                          role="client" if k else "server")
        app = b.start()
        app.utc = lambda: int(begin + (time.time() - real) * o.fast)
        b.tasks.append(asyncio.create_task(app.schedules()))
        b.tasks.append(asyncio.create_task(cheer.run(app)))     # the real CheerLights feed
        boards.append(b)
    handle = api.handle

    async def with_picture(app, method, path, body):
        if path == "/sim/frame":
            return 200, [{"id": b.id, "name": b.app.cfg["name"], "role": b.app.cfg["role"],
                          "leds": b.picture()} for b in boards]
        return await handle(app, method, path, body)
    api.handle = with_picture
    with open(os.path.join(ROOT, "device/app/www/index.html")) as f:
        page = f.read().replace("<body>", "<body>" + STRIP)
    for k, b in enumerate(boards):
        with open(b.root + "/index.html", "w") as f:
            f.write(page)
        await web.start(b.app, b.root, o.port + k, "0.0.0.0" if o.lan else "127.0.0.1")
    print("Open http://localhost:%d   (Ctrl-C to stop)" % o.port, flush=True)
    await asyncio.gather(*[t for b in boards for t in b.tasks])


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--boards", type=int, default=4)
    a.add_argument("--leds", type=int, help="the same number for every board")
    a.add_argument("--port", type=int, default=8080)
    a.add_argument("--lan", action="store_true")
    a.add_argument("--at", help="pretend it is this date and time")
    a.add_argument("--fast", type=float, default=1, help="run the clock this many times faster")
    try:
        asyncio.run(main(a.parse_args()))
    except KeyboardInterrupt:
        pass
