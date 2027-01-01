#!/usr/bin/env python3
"""Browser dashboard for the SoilBot host simulator.

    esphome compile sim/soilbot-host.yaml      # once, or after changing packages/ or plants/
    python tools/sim_dashboard.py              # starts the sim (if not running) -> http://localhost:8080

Drag a zone's SIM sensor slider (capacitive: lower mV = wetter), pick plants, capture
calibration; the 20x4 LCD is drawn from the same render_lcd() the real display uses.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import socket
import sys
import tempfile
from pathlib import Path

from aiohttp import WSMsgType, web

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "e2e"))
from simharness import API_PORT, SIM_BINARY, Sim, SimProcess  # noqa: E402

logging.getLogger("aioesphomeapi").setLevel(logging.CRITICAL)

# 5x8 bitmaps, identical to packages/device.yaml user_characters; keyed by the
# ASCII stand-ins render_lcd(ascii=true) emits.
GLYPHS = {
    "~": [4, 4, 14, 14, 31, 31, 14, 0],       # drop
    "*": [10, 14, 31, 14, 4, 4, 14, 14],      # flower
    "^": [0, 10, 10, 10, 10, 14, 14, 0],      # low glass
    "#": [0, 10, 14, 4, 4, 14, 10, 0],        # bone
    "@": [0, 0, 10, 31, 14, 4, 0, 0],         # heart
    "$": [21, 14, 27, 14, 21, 0, 0, 0],       # sun
}


def load_plants() -> dict[str, dict]:
    out = {}
    for p in sorted((ROOT / "plants").glob("*.json")):
        d = json.loads(p.read_text())
        out[d["name"]] = {k: d[k] for k in ("tooWetAbove", "happyAbove", "thirstyAbove", "estimate")}
    return out


def snapshot(sim: Sim) -> dict:
    zones: dict[str, dict] = {}
    for name, ent in sim.entities.items():
        m = re.match(r"Zone (\d+) (.+)$", name)
        if not m:
            continue
        z = zones.setdefault(m.group(1), {"n": int(m.group(1))})
        val = sim.value(name)
        if isinstance(val, float) and val != val:  # NaN -> null for JSON
            val = None
        z[m.group(2)] = val
        if m.group(2) == "plant":
            z["options"] = list(getattr(ent, "options", []))
    return {"lcd": sim.lcd(), "zones": sorted(zones.values(), key=lambda z: z["n"])}


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SoilBot Sim</title>
<style>
:root{--bg:#f4f1ea;--ink:#1f2a1f;--muted:#6b756b;--card:#fff;--line:#ddd6c8;--accent:#2f6b3a;
--dry:#b5651d;--need:#d9a441;--great:#3c8d4f;--wet:#2d6fb3}
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,sans-serif;background:var(--bg);color:var(--ink)}
header{padding:20px 24px 4px}h1{margin:0;font-size:22px}header p{margin:4px 0 0;color:var(--muted)}
main{display:grid;grid-template-columns:minmax(0,auto) 1fr;gap:20px;padding:16px 24px 32px;align-items:start}
@media(max-width:900px){main{grid-template-columns:1fr}}
.lcdwrap{background:#1d3b1f;padding:14px;border-radius:10px;box-shadow:inset 0 0 0 3px #0e1f10}
.lcd{display:grid;grid-template-columns:repeat(20,18px);grid-auto-rows:27px;gap:2px;background:#8fbc5a;padding:10px;border-radius:4px}
.cell{display:flex;align-items:center;justify-content:center;font:bold 19px/1 ui-monospace,monospace;color:#18301a}
.cell svg{width:15px;height:24px}
.lcdnote{color:#c7dcb2;font-size:12px;margin-top:8px}
.zones{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px}
.card h2{margin:0 0 4px;font-size:17px;display:flex;justify-content:space-between;align-items:baseline}
.status{font-weight:600}.pct{font-variant-numeric:tabular-nums;color:var(--muted);font-weight:500}
.bar{position:relative;height:14px;border-radius:7px;margin:12px 0 4px;overflow:hidden;display:flex}
.bar span{height:100%}.marker{position:absolute;top:-3px;width:3px;height:20px;background:var(--ink);border-radius:2px}
.legend{display:flex;justify-content:space-between;font-size:12px;color:var(--muted)}
label{display:block;font-size:13px;color:var(--muted);margin-top:12px}
input[type=range]{width:100%;accent-color:var(--accent)}
select,input[type=number]{font:inherit;padding:5px 8px;border:1px solid var(--line);border-radius:6px;background:#fff;width:100%}
.row{display:grid;grid-template-columns:1fr 1fr;gap:10px}
button{font:inherit;padding:6px 10px;border:1px solid var(--accent);color:var(--accent);background:#fff;border-radius:6px;cursor:pointer;width:100%;margin-top:6px}
button:hover{background:#eef5ef}.est{font-size:12px;color:var(--dry)}
.off{opacity:.5}
</style></head><body>
<header><h1>SoilBot Sim</h1><p>The real zone logic compiled for Linux. Slide a sensor: lower mV means wetter soil (capacitive).</p></header>
<main><section><div class="lcdwrap"><div class="lcd" id="lcd"></div>
<div class="lcdnote">20x4 LCD &middot; pages rotate every 5 s</div></div></section>
<section class="zones" id="zones"></section></main>
<script>
const GLYPHS=__GLYPHS__, PLANTS=__PLANTS__;
const COLORS={dry:'var(--dry)',need:'var(--need)',great:'var(--great)',wet:'var(--wet)'};
const lcd=document.getElementById('lcd');
for(let i=0;i<80;i++){const c=document.createElement('div');c.className='cell';lcd.appendChild(c)}
function glyphSvg(rows){let r='';rows.forEach((b,y)=>{for(let x=0;x<5;x++)if(b&(16>>x))r+=`<rect x="${x}" y="${y}" width=".9" height=".9"/>`});
 return `<svg viewBox="0 0 5 8" fill="#18301a">${r}</svg>`}
function drawLcd(rows){rows.forEach((row,r)=>{[...row.padEnd(20)].slice(0,20).forEach((ch,c)=>{
 const el=lcd.children[r*20+c];const key=GLYPHS[ch]?'g'+ch:ch;if(el.dataset.k===key)return;el.dataset.k=key;
 if(GLYPHS[ch])el.innerHTML=glyphSvg(GLYPHS[ch]);else el.textContent=ch})})}
const ws=new WebSocket(`ws://${location.host}/ws`);const send=m=>ws.readyState===1&&ws.send(JSON.stringify(m));
const zonesEl=document.getElementById('zones');let built=false;
function band(p){const l=[['dry',p.thirstyAbove],['need',p.happyAbove-p.thirstyAbove],['great',p.tooWetAbove-p.happyAbove],['wet',100-p.tooWetAbove]];
 return l.map(([k,w])=>`<span style="width:${w}%;background:${COLORS[k]}"></span>`).join('')}
function build(zones){zonesEl.innerHTML=zones.map(z=>`<div class="card" id="z${z.n}">
 <h2>Zone ${z.n} <span class="pct" data-f="pct"></span></h2><div class="status" data-f="status"></div>
 <div class="bar" data-f="bar"></div><div class="legend"><span>dry</span><span>need water</span><span>great</span><span>too wet</span></div>
 <label>SIM sensor: <b data-f="mvtxt"></b> mV</label>
 <input type="range" min="0" max="3300" step="10" data-f="mv" oninput="this.dataset.busy=1;this.parentNode.querySelector('[data-f=mvtxt]').textContent=this.value"
   onchange="delete this.dataset.busy;send({t:'number',name:'Zone ${z.n} SIM sensor mV',v:+this.value})">
 <label>Plant <span class="est" data-f="est"></span></label><select data-f="plant" onchange="send({t:'select',name:'Zone ${z.n} plant',v:this.value})">
 ${(z.options||[]).map(o=>`<option>${o}</option>`).join('')}</select>
 <div class="row"><div><label>Dry mV</label><input type="number" data-f="dry" onchange="send({t:'number',name:'Zone ${z.n} dry mV',v:+this.value})">
 <button onclick="send({t:'press',name:'Zone ${z.n} capture dry'})">Capture dry</button></div>
 <div><label>Wet mV</label><input type="number" data-f="wet" onchange="send({t:'number',name:'Zone ${z.n} wet mV',v:+this.value})">
 <button onclick="send({t:'press',name:'Zone ${z.n} capture wet'})">Capture wet</button></div></div></div>`).join('');built=true}
function setv(el,v){if(document.activeElement!==el&&!el.dataset.busy&&v!=null)el.value=v}
function update(s){drawLcd(s.lcd);if(!built&&s.zones.length)build(s.zones);
 s.zones.forEach(z=>{const c=document.getElementById('z'+z.n);if(!c)return;const f=n=>c.querySelector(`[data-f=${n}]`);
  f('status').textContent=z.status||'';f('pct').textContent=z.moisture==null?'--':Math.round(z.moisture)+' %';
  const p=PLANTS[z.plant];if(p){f('bar').innerHTML=band(p)+(z.moisture==null?'':`<i class="marker" style="left:calc(${z.moisture}% - 1px)"></i>`);
   f('est').textContent=p.estimate?'(estimated bands, tune on hardware)':''}
  setv(f('mv'),z['SIM sensor mV']);if(!f('mv').dataset.busy)f('mvtxt').textContent=Math.round(z['SIM sensor mV']??0);
  setv(f('plant'),z.plant);setv(f('dry'),z['dry mV']);setv(f('wet'),z['wet mV'])})}
ws.onmessage=e=>update(JSON.parse(e.data));ws.onclose=()=>document.title='SoilBot Sim (disconnected)';
</script></body></html>"""


async def serve(port: int, sim: Sim) -> None:
    page = PAGE.replace("__GLYPHS__", json.dumps(GLYPHS)).replace("__PLANTS__", json.dumps(load_plants()))

    async def index(_):
        return web.Response(text=page, content_type="text/html")

    async def ws_handler(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)

        async def pump():
            while not ws.closed:
                await ws.send_str(json.dumps(snapshot(sim)))
                await asyncio.sleep(0.25)

        task = asyncio.create_task(pump())
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                m = json.loads(msg.data)
                if m.get("name") not in sim.entities:
                    continue
                key = sim.entities[m["name"]].key
                if m["t"] == "number":
                    sim.client.number_command(key, float(m["v"]))
                elif m["t"] == "select":
                    sim.client.select_command(key, str(m["v"]))
                elif m["t"] == "press":
                    sim.client.button_command(key)
        finally:
            task.cancel()
        return ws

    app = web.Application()
    app.add_routes([web.get("/", index), web.get("/ws", ws_handler)])
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    print(f"SoilBot sim dashboard: http://localhost:{port}")
    await asyncio.Event().wait()


def api_listening() -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", API_PORT)) == 0


async def amain(args) -> None:
    proc = None
    if not api_listening():
        if not SIM_BINARY.exists():
            raise SystemExit("sim not built: esphome compile sim/soilbot-host.yaml")
        prefdir = Path(args.prefdir or tempfile.mkdtemp(prefix="soilbot-sim-"))
        proc = SimProcess(prefdir)
        proc.start()
        print(f"started sim ({SIM_BINARY.name}), prefs in {prefdir}")
    sim = await Sim().connect()
    try:
        await serve(args.port, sim)
    finally:
        await sim.close()
        if proc:
            proc.stop()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--prefdir", help="keep sim settings here between runs (default: fresh temp dir)")
    try:
        asyncio.run(amain(ap.parse_args()))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
