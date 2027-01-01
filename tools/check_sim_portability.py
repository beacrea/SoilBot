#!/usr/bin/env python3
"""Keep sim/hw runnable by BOTH Wokwi and Velxio CI (Velxio reads wokwi.toml,
diagram.json and Wokwi scenario YAML, but supports only a common subset)."""
from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path

import yaml

HW = Path(__file__).resolve().parents[1] / "sim" / "hw"
STEPS = {"delay", "wait-serial", "write-serial", "set-control", "expect-pin", "take-screenshot"}


def check() -> list[str]:
    errs: list[str] = []
    toml = tomllib.loads((HW / "wokwi.toml").read_text()).get("wokwi", {})
    if "elf" in toml:
        errs.append("wokwi.toml: remove `elf` (Velxio refuses ELF for ESP32; use `firmware`)")
    if not str(toml.get("firmware", "")).endswith(".bin"):
        errs.append("wokwi.toml: `firmware` must point at the merged .bin image")
    diagram = json.loads((HW / "diagram.json").read_text())
    ids = {p["id"] for p in diagram["parts"]}
    for p in diagram["parts"]:
        if p["type"].startswith("chip-"):
            errs.append(f"diagram.json: custom chip {p['id']} (unsupported in Velxio CI)")
    for f in sorted((HW / "scenarios").glob("*.yaml")):
        sc = yaml.safe_load(f.read_text())
        for n, step in enumerate(sc.get("steps", [])):
            (kind, arg), = step.items()
            where = f"{f.name} step {n}"
            if kind not in STEPS:
                errs.append(f"{where}: `{kind}` is not in the Wokwi/Velxio common subset")
            if kind == "take-screenshot" and "compare-with" in (arg or {}):
                errs.append(f"{where}: compare-with unsupported in Velxio CI (use save-to)")
            if isinstance(arg, dict) and "part-id" in arg and arg["part-id"] not in ids:
                errs.append(f"{where}: part-id {arg['part-id']} not in diagram.json")
    return errs


if __name__ == "__main__":
    errs = check()
    print("\n".join(f"error: {e}" for e in errs) or "ok: sim/hw is Wokwi/Velxio portable")
    sys.exit(1 if errs else 0)
