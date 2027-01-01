"""End-to-end tests: the real ESPHome zone config, compiled for Linux, driven over the native API.

Build first:  esphome compile sim/soilbot-host.yaml
Run:          python -m unittest discover -s tests/e2e -p 'test_*.py'
(set SOILBOT_SIM_BUILD=1 to compile from the test, with `esphome` on PATH)
"""
from __future__ import annotations

import asyncio
import math
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from simharness import SIM_BINARY, Sim, SimProcess, build  # noqa: E402

import logging

logging.getLogger("aioesphomeapi").setLevel(logging.CRITICAL)  # connect-retry noise

# Default plant 87/65/50; default calibration dry 2700 mV / wet 1300 mV (capacitive: wetter = lower).
# pct = (2700 - mV) / 1400 * 100
MV_TOO_WET, MV_GREAT, MV_NEED, MV_DRY = 1370, 1650, 1930, 2420  # 95 %, 75 %, 55 %, 20 %


def setUpModule():
    if os.environ.get("SOILBOT_SIM_BUILD") == "1":
        build(os.environ.get("ESPHOME", "esphome"))
    if not SIM_BINARY.exists():
        raise unittest.SkipTest(f"sim not built: run `esphome compile sim/soilbot-host.yaml` ({SIM_BINARY})")


class SimTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.prefdir = Path(tempfile.mkdtemp(prefix="soilbot-prefs-"))
        self.proc = SimProcess(self.prefdir)
        self.proc.start()
        self.sim = await Sim().connect()
        await self.sim.wait_for("Zone 1 status", lambda v: v != "")

    async def asyncTearDown(self):
        try:
            await self.sim.close()
        finally:
            self.proc.stop()
            if os.environ.get("SOILBOT_KEEP_LOGS") != "1":
                shutil.rmtree(self.prefdir, ignore_errors=True)

    async def restart(self):
        await self.sim.close()
        self.proc.stop()
        self.proc = SimProcess(self.prefdir)
        self.proc.start()
        self.sim = await Sim().connect()
        await self.sim.wait_for("Zone 1 status", lambda v: v != "")


class TestBands(SimTestCase):
    async def test_sweep_all_four_bands(self):
        s = self.sim
        for mv, pct, text in ((MV_DRY, 20, "Dry as bones!"), (MV_NEED, 55, "Need some water"),
                              (MV_GREAT, 75, "Doing great"), (MV_TOO_WET, 95, "Too much water!")):
            with self.subTest(mv=mv):
                await s.set_number("Zone 1 SIM sensor mV", mv)
                await s.wait_eq("Zone 1 status", text)
                await s.wait_for("Zone 1 moisture", lambda v: abs(v - pct) < 1)

    async def test_plant_choice_changes_band_at_same_moisture(self):
        s = self.sim
        await s.set_number("Zone 1 SIM sensor mV", 1900)  # 57 %
        await s.select("Zone 1 plant", "Cactus")       # 65/35/15
        await s.wait_eq("Zone 1 status", "Doing great")
        await s.select("Zone 1 plant", "Boston Fern")  # 92/75/55
        await s.wait_eq("Zone 1 status", "Need some water")

    async def test_zones_are_independent(self):
        s = self.sim
        await s.set_number("Zone 1 SIM sensor mV", MV_TOO_WET)
        await s.select("Zone 1 plant", "Pothos")
        await s.wait_eq("Zone 1 status", "Too much water!")
        await asyncio.sleep(2.5)
        await s.wait_eq("Zone 2 status", "Dry as bones!", timeout=3)
        await s.wait_eq("Zone 2 plant", "Default", timeout=3)

    async def test_readings_clamp(self):
        s = self.sim
        await s.set_number("Zone 1 SIM sensor mV", 3300)
        await s.wait_for("Zone 1 moisture", lambda v: v == 0)
        await s.set_number("Zone 1 SIM sensor mV", 0)
        await s.wait_for("Zone 1 moisture", lambda v: v == 100)


class TestCalibration(SimTestCase):
    async def test_capture_buttons(self):
        s = self.sim
        await s.set_number("Zone 1 SIM sensor mV", 2900)
        await s.wait_for("Zone 1 sensor", lambda v: abs(v - 2900) < 1)
        await s.press("Zone 1 capture dry")
        await s.wait_for("Zone 1 dry mV", lambda v: abs(v - 2900) < 1)
        await s.set_number("Zone 1 SIM sensor mV", 1200)
        await s.wait_for("Zone 1 sensor", lambda v: abs(v - 1200) < 1)
        await s.press("Zone 1 capture wet")
        await s.wait_for("Zone 1 wet mV", lambda v: abs(v - 1200) < 1)
        await s.wait_for("Zone 1 moisture", lambda v: v == 100)

    async def test_uncalibrated_span_reports_calibrate_me(self):
        s = self.sim
        await s.set_number("Zone 1 dry mV", 1500)
        await s.set_number("Zone 1 wet mV", 1480)  # span < 100 mV
        await s.wait_eq("Zone 1 status", "Calibrate me")
        await s.wait_for("Zone 1 moisture", lambda v: math.isnan(v), timeout=5)

    async def test_plant_and_calibration_survive_restart(self):
        s = self.sim
        await s.select("Zone 2 plant", "Snake Plant")
        await s.set_number("Zone 2 dry mV", 2950)
        await asyncio.sleep(3)  # flash_write_interval: 2s
        await self.restart()
        await self.sim.wait_eq("Zone 2 plant", "Snake Plant")
        await self.sim.wait_for("Zone 2 dry mV", lambda v: abs(v - 2950) < 1)
        # states arrive asynchronously after reconnect: wait, don't read once
        await self.sim.wait_eq("Zone 1 plant", "Default")


class TestLcdMirrorAndLogs(SimTestCase):
    async def test_lcd_pages_show_each_zone(self):
        s = self.sim
        await s.select("Zone 1 plant", "Pothos")
        await s.set_number("Zone 1 SIM sensor mV", 1890)  # 57.9 % -> pothos 85/60/40: need water (off the 60 % edge)
        await s.wait_lcd(["-- Pothos (z1) -----",
                          "Moisture: 58%       ",
                          "^^^ Need some water ",
                          "zone 1/2     1890 mV"])
        await s.wait_lcd(["-- Default (z2) ----",
                          "Moisture: 0%        ",
                          "### Dry as bones!   ",
                          "zone 2/2     2700 mV"])

    async def test_log_line_on_band_change(self):
        s = self.sim
        await s.set_number("Zone 1 SIM sensor mV", MV_GREAT)
        await s.wait_eq("Zone 1 status", "Doing great")
        await asyncio.sleep(0.5)
        self.assertIn("z1 GREAT Default 1650mV 75%", self.proc.log())


class TestSafety(SimTestCase):
    async def test_no_actuator_entities_or_none_on(self):
        from aioesphomeapi import SwitchInfo, ValveInfo

        actuators = [e for e in self.sim.entities.values() if isinstance(e, (SwitchInfo, ValveInfo))]
        await asyncio.sleep(1)
        for e in actuators:
            self.assertFalse(self.sim.value(e.name), f"{e.name} is ON at boot")
        # Pump control isn't implemented yet; if this fails, a safety review is due (see AGENTS.md).
        self.assertEqual(actuators, [])


if __name__ == "__main__":
    unittest.main()
