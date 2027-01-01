#!/usr/bin/env python3
"""Check SoilBot zone wiring in the ESPHome configs (rules ESPHome itself doesn't know).

- every zone package has exactly one matching source package, and vice versa
- zone_id unique, zone_index unique and 0-7 (LCD registry size)
- ADC pins: ADC1 only (GPIO1-10; ADC2 is unusable with wifi), never strapping GPIO3,
  never the I2C pins (GPIO17/18), each used once
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = ["soilbot.yaml", "sim/soilbot-host.yaml", "sim/hw/soilbot-hwsim.yaml", "sim/qemu/soilbot-qemu.yaml"]
ALLOWED_ADC = {f"GPIO{n}" for n in (1, 2, 4, 5, 6, 7, 8, 9, 10)}
MAX_ZONES = 8


class Tagged(dict):
    pass


def _tag(loader, suffix, node):
    if isinstance(node, yaml.MappingNode):
        d = Tagged(loader.construct_mapping(node, deep=True))
        return d
    if isinstance(node, yaml.ScalarNode):
        return Tagged(file=loader.construct_scalar(node))
    return None


class Loader(yaml.SafeLoader):
    pass


Loader.add_multi_constructor("!", _tag)


def check(path: Path) -> list[str]:
    cfg = yaml.load(path.read_text(), Loader=Loader) or {}
    errs: list[str] = []
    zones: dict[str, dict] = {}
    sources: dict[str, dict] = {}
    for key, pkg in (cfg.get("packages") or {}).items():
        if not isinstance(pkg, dict):
            continue
        f, v = str(pkg.get("file", "")), pkg.get("vars") or {}
        if f.endswith("zone.yaml"):
            zid = str(v.get("zone_id"))
            if zid in zones:
                errs.append(f"{key}: duplicate zone_id {zid}")
            zones[zid] = v
        elif "zone-source-" in f:
            zid = str(v.get("zone_id"))
            if zid in sources:
                errs.append(f"{key}: second source for {zid}")
            sources[zid] = {**v, "_file": f}
    if not zones:
        errs.append("no zones defined")
    if len(zones) > MAX_ZONES:
        errs.append(f"{len(zones)} zones; the LCD registry holds {MAX_ZONES}")
    for zid in zones.keys() - sources.keys():
        errs.append(f"zone {zid} has no zone-source-* package")
    for zid in sources.keys() - zones.keys():
        errs.append(f"source for {zid} has no zone.yaml package")
    idx = [z.get("zone_index") for z in zones.values()]
    for zid, z in zones.items():
        if not isinstance(z.get("zone_index"), int) or not 0 <= z["zone_index"] < MAX_ZONES:
            errs.append(f"zone {zid}: zone_index must be 0-{MAX_ZONES - 1}")
    if len(set(idx)) != len(idx):
        errs.append(f"duplicate zone_index values: {idx}")
    pins: dict[str, str] = {}
    for zid, s in sources.items():
        if "adc" not in s["_file"]:
            continue
        pin = str(s.get("adc_pin", "")).upper()
        if pin not in ALLOWED_ADC:
            errs.append(f"zone {zid}: adc_pin {pin or '?'} not allowed (ADC1 GPIO1,2,4-10 only)")
        if pin in pins:
            errs.append(f"zone {zid}: adc_pin {pin} already used by {pins[pin]}")
        pins[pin] = zid
    return errs


def main() -> int:
    bad = 0
    for rel in CONFIGS:
        errs = check(ROOT / rel)
        for e in errs:
            print(f"error: {rel}: {e}")
        bad += len(errs)
        if not errs:
            print(f"ok: {rel}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
