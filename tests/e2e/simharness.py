"""Boot the ESPHome host build of SoilBot and drive it through the native API.

Shared by tests/e2e/test_host_sim.py and tools/sim_dashboard.py.
"""
from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import time
from pathlib import Path

from aioesphomeapi import APIClient

ROOT = Path(__file__).resolve().parents[2]
SIM_YAML = ROOT / "sim" / "soilbot-host.yaml"
SIM_BINARY = ROOT / "sim" / ".esphome" / "build" / "soilbot-sim" / ".pioenvs" / "soilbot-sim" / "program"
API_PORT = 6053


def build(esphome: str = "esphome") -> Path:
    subprocess.run([esphome, "compile", str(SIM_YAML)], check=True, cwd=ROOT)
    return SIM_BINARY


class SimProcess:
    """The compiled host binary, with an isolated preferences dir."""

    def __init__(self, prefdir: Path, binary: Path = SIM_BINARY, log: Path | None = None):
        self.prefdir, self.binary, self.log_path = prefdir, binary, log or prefdir / "sim.log"
        self.proc: subprocess.Popen | None = None

    def start(self) -> None:
        env = dict(os.environ, ESPHOME_PREFDIR=str(self.prefdir))
        self._log = open(self.log_path, "ab")
        self.proc = subprocess.Popen([str(self.binary)], env=env, stdout=self._log, stderr=subprocess.STDOUT)

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        if getattr(self, "_log", None):
            self._log.close()

    def log(self) -> str:
        return self.log_path.read_text(errors="replace")


class Sim:
    """Native-API view of the sim: entities by name, live states, typed setters."""

    def __init__(self, host: str = "127.0.0.1", port: int = API_PORT):
        self.client = APIClient(host, port, None)
        self.entities: dict[str, object] = {}
        self.by_key: dict[int, object] = {}
        self.states: dict[str, object] = {}

    async def connect(self, timeout: float = 15.0) -> "Sim":
        deadline = time.monotonic() + timeout
        while True:
            try:
                await self.client.connect(login=True)
                break
            except Exception:
                if time.monotonic() > deadline:
                    raise
                await asyncio.sleep(0.3)
        ents, _ = await self.client.list_entities_services()
        for e in ents:
            self.entities[e.name] = e
            self.by_key[e.key] = e
        self.client.subscribe_states(self._on_state)
        return self

    def _on_state(self, s) -> None:
        e = self.by_key.get(s.key)
        if e is not None:
            self.states[e.name] = s

    async def close(self) -> None:
        await self.client.disconnect()

    def value(self, name: str):
        s = self.states.get(name)
        return None if s is None or getattr(s, "missing_state", False) else s.state

    async def wait_for(self, name: str, pred, timeout: float = 10.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            v = self.value(name)
            if v is not None and pred(v):
                return v
            await asyncio.sleep(0.1)
        raise AssertionError(f"{name!r} never satisfied predicate; last value {self.value(name)!r}")

    async def wait_eq(self, name: str, want, timeout: float = 10.0):
        return await self.wait_for(name, lambda v: v == want, timeout)

    def _key(self, name: str) -> int:
        return self.entities[name].key

    async def set_number(self, name: str, value: float) -> None:
        self.client.number_command(self._key(name), value)
        await self.wait_for(name, lambda v: abs(v - value) < 0.5)

    async def select(self, name: str, option: str) -> None:
        self.client.select_command(self._key(name), option)
        await self.wait_eq(name, option)

    async def press(self, name: str) -> None:
        self.client.button_command(self._key(name))
        await asyncio.sleep(0.3)

    def lcd(self) -> list[str]:
        return [self.value(f"LCD row {i}") or "" for i in range(1, 5)]

    async def wait_lcd(self, want: list[str], timeout: float = 20.0) -> list[str]:
        """Rows refresh on independent 1 s timers and pages flip every 5 s, so poll
        until all four rows match as one consistent snapshot."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.lcd() == want:
                return want
            await asyncio.sleep(0.1)
        raise AssertionError(f"LCD never showed {want!r}; last {self.lcd()!r}")
