# SoilBot

[![CI](https://github.com/beacrea/SoilBot/actions/workflows/ci.yml/badge.svg)](https://github.com/beacrea/SoilBot/actions/workflows/ci.yml)

A data-driven support system for keeping plants alive on autopilot. SoilBot reads soil moisture per **zone** (a pot or group of pots), works out whether each plant is thirsty *for that plant*, and shows it on a 20x4 LCD and a built-in web UI.

- **v1 (2019):** Arduino RedBoard, one resistive probe, hand-tuned thresholds. Kept in [`legacy/v1/SoilBot`](legacy/v1/SoilBot/SoilBot.ino).
- **v2 (now):** [ESPHome](https://esphome.io) on an ESP32-S3, capacitive sensors, per-pot calibration, a linted plant library, and a simulator you can run without any hardware.

![SoilBot host simulator dashboard](docs/sim-dashboard.png)

## Quick start

**No hardware yet?** Run the simulator (Linux/macOS, needs a C++ compiler):

```bash
pip install -r tools/requirements.txt
esphome compile sim/soilbot-host.yaml
python tools/sim_dashboard.py          # -> http://localhost:8080
```

**On the device:**

```bash
pip install -r tools/requirements.txt
cp secrets.example.yaml secrets.yaml   # fill in wifi + passwords
esphome run soilbot.yaml               # first flash over USB, later over wifi
```

Then open `http://soilbot.local` (user `admin`, your `web_password`), calibrate each zone and pick its plant.

## How readings work

```
sensor mV  ──(pot calibration)──▶  moisture %  ──(plant profile)──▶  band
```

1. **Calibration (per pot):** `dry mV` is the reading in bone-dry soil (0 %), `wet mV` just after a thorough watering (100 %). Capacitive sensors read *lower* when wet; SoilBot handles either direction.
2. **Plant profile (per zone):** three thresholds split 0–100 % into four bands:

   | % | Band | LCD |
   |---|---|---|
   | > `tooWetAbove` | Too much water! | drop glyphs |
   | > `happyAbove` | Doing great | flower glyphs |
   | > `thirstyAbove` | Need some water | low-glass glyphs |
   | otherwise | Dry as bones! | bone glyphs |

   A span under 100 mV between dry and wet shows **Calibrate me** instead of guessing.

**Why calibrate per pot?** Soil changes what the sensor sees, even though the plant's needs stay the same:
- **Texture:** clay holds water tightly and reads wet while roots can't get at much of it; gritty or sandy mixes drain and read dry.
- **Salts and fertiliser:** dissolved ions shift readings, and the shift drifts between flushes. Capacitive sensors are less affected than resistive ones, but not immune.
- **Perlite, bark, air gaps:** less contact means lower, noisier readings.

So each pot gets its own calibration, and plant profiles stay portable across soils. **Recalibrate after repotting, changing mix, moving the probe, or heavy fertilising.**

## Calibrating a pot

In the web UI (or the sim dashboard), for each zone:
1. Probe in **bone-dry** soil from that pot, wait for the reading to settle, press **Capture dry**.
2. **Water thoroughly** until it drains, wait ~10 minutes, press **Capture wet**.

Values can also be typed into `dry mV` / `wet mV`. They survive reboots.

## Hardware

| Part | Notes |
|---|---|
| [ESP32-S3-DevKitC-1](https://www.espressif.com/en/products/devkits) (or Arduino Nano ESP32) | wifi, ten ADC1 channels, lots of headroom |
| Capacitive soil sensor (v1.2/v2.0 style, or DFRobot SEN0308), one per zone | **power from 3.3 V**: at 5 V the output can exceed the ESP32 ADC range |
| 20x4 HD44780 LCD with PCF8574 I2C backpack (address 0x27) | the same display as v1 |
| BSS138 bidirectional level shifter (4-channel) | the backpack runs at 5 V and its pull-ups would put 5 V on the ESP32's 3.3 V I2C pins |
| *(future)* relay board + pump(s) | see Roadmap; not wired into firmware yet |

Why capacitive: resistive probes like v1's SparkFun sensor corrode through electrolysis, lasting weeks where capacitive probes last seasons.

### Wiring

| From | To |
|---|---|
| Zone 1 sensor AOUT / VCC / GND | GPIO1 / 3V3 / GND |
| Zone 2 sensor AOUT / VCC / GND | GPIO2 / 3V3 / GND |
| Level shifter LV / HV / GND | 3V3 / 5V / GND |
| ESP32 GPIO17 (SDA), GPIO18 (SCL) | shifter LV1, LV2 → HV1, HV2 → LCD SDA, SCL |
| LCD VCC / GND | 5V / GND |

**Pin rules** (checked by `tools/check_config.py`): sensors on **ADC1 only: GPIO1, 2, 4–10**. ADC2 stops working once wifi is on; GPIO3 is a strapping pin. Keep strapping pins (0, 3, 45, 46), I2C (17, 18) and USB (19, 20) free of anything that switches a load: strapping pins glitch at boot, and a pump on one fires on every reset.

## Adding a zone

In `soilbot.yaml`, copy a zone pair and give it a new `zone_id`, the next `zone_index` (0–7, the LCD page order) and a free ADC1 pin:

```yaml
  zone3: !include
    file: packages/zone.yaml
    vars: {zone_id: z3, zone_index: 2, zone_name: "Zone 3"}
  zone3_source: !include
    file: packages/zone-source-adc.yaml
    vars: {zone_id: z3, zone_name: "Zone 3", adc_pin: GPIO4}
```

Then run `python tools/check_config.py`. Up to 8 zones.

## Plant library

Plants live in [`plants/`](plants/), one JSON file each, validated against [`schema/plant.schema.json`](schema/plant.schema.json) and compiled into the firmware. Every zone picks from the whole library at runtime.

| Plant | Category | too wet > | great > | need water > |
|---|---|---|---|---|
| Basil | herb | 88 | 65 | 45 |
| Boston Fern | fern | 92 | 75 | 55 |
| Cactus | cactus | 65 | 35 | 15 |
| Calathea | tropical | 90 | 70 | 50 |
| Default | general | 87 | 65 | 50 |
| Monstera | aroid | 85 | 60 | 40 |
| Peace Lily | tropical | 90 | 70 | 50 |
| Pothos | aroid | 85 | 60 | 40 |
| Snake Plant | succulent | 70 | 40 | 20 |
| Succulent | succulent | 70 | 40 | 20 |
| Tomato | vegetable | 88 | 65 | 45 |

All of these are **starting estimates** (`"estimate": true`). `Default` carries v1's bench-tested thresholds (raw 870/652/500), which came from a different, resistive sensor. Tune them against your own calibrated pots and flip `estimate` to `false`.

### Adding a plant

```bash
cp templates/plant.template.json plants/jade.json   # set "id": "jade", name, bands
python tools/profiles.py lint --fix                  # schema + band order/gaps + formatting
python tools/profiles.py generate                    # refresh generated/
esphome run soilbot.yaml
```

Lint rules: `id` matches the filename; names are unique and at most 16 LCD-safe characters; aliases are unique library-wide; `tooWetAbove > happyAbove > thirstyAbove` with gaps of at least 5 %. `python tools/profiles.py list [--category succulent]` prints the library.

Renaming a plant's `name` is safe. Renaming its `id` resets any zone using it to Default, because zones remember plants by id.

### Importing from OpenPlantbook

[OpenPlantbook](https://open.plantbook.io) is a crowd-sourced plant-care database with per-species `min_soil_moist` / `max_soil_moist`. SoilBot can import one plant at a time, at build time. The device never talks to it.

```bash
export OPB_CLIENT_ID=...  OPB_CLIENT_SECRET=...      # free account at open.plantbook.io -> API credentials
python tools/profiles.py import-openplantbook "capsicum"            # lists matches
python tools/profiles.py import-openplantbook "capsicum" --pick 0   # writes plants/capsicum_annuum.json
python tools/profiles.py generate
```

Mapping: `thirstyAbove = min`, `tooWetAbove = max`, `happyAbove = min + 25 % of the span` (e.g. 20–65 → 20/31/65). Caveats:
- **Different % scales.** OpenPlantbook's % comes from contributors' own sensors, not from your pot's calibration, so imports are marked `estimate` and keep the raw min/max (`sourceMinMoist`/`sourceMaxMoist`) so the mapping can be re-run.
- **Narrow ranges** that break the 5 % gap rule are written anyway and flagged by lint for hand-tuning.
- Names are sanitised to LCD-safe ASCII. Care text isn't imported. Responses are cached in `.cache/` (gitignored) to respect rate limits.
- OpenPlantbook doesn't state a licence for its data, so only derived thresholds plus the `pid` reference get committed. Don't mirror it in bulk.

## Simulation

Three layers, each catching different bugs:

1. **Host simulator (open source, no hardware).** `sim/soilbot-host.yaml` compiles the real zone packages for Linux with ESPHome's [host platform](https://esphome.io/components/host/). Sliders replace the ADC and the LCD is mirrored as text. `tools/sim_dashboard.py` serves the browser GUI above (ESPHome's `web_server` isn't available on host, so the dashboard uses the native API). `tests/e2e` drives the same build in CI.
2. **Hardware simulator.** [`sim/hw/`](sim/hw/) holds an ESP32-S3 + LCD2004 + slide-pot circuit (`diagram.json`), `wokwi.toml` and scenarios that run the actual firmware image. Open `sim/hw` with the [Wokwi VS Code extension](https://docs.wokwi.com/vscode/getting-started) after `esphome compile sim/hw/soilbot-hwsim.yaml`. Wokwi is free for open-source and personal use; its core isn't open source.
3. **Velxio** ([AGPLv3](https://github.com/davidmonterocrespo24/velxio), self-hostable) reads the same `wokwi.toml`, `diagram.json` and scenarios, so it's a drop-in alternative CI runner (`velxio/velxio-ci-action@v1`). Its CI needs a paid plan; the free plan has no CI minutes. Its 3D *Worlds* greenhouse (plants that droop or drown) is a great fit for testing pump logic later, though it appears to be a hosted feature rather than part of the self-hosted build. `tools/check_sim_portability.py` keeps `sim/hw` inside the subset both tools support.

*Not yet:* SimulIDE (ESP32 support is experimental: GPIO/I2C only) and Renode (ESP32-S3 peripherals would need custom models).

What no simulator covers: soil physics, the 5 V pull-up problem the level shifter solves, and relay/pump electrical behaviour. That's bench work.

## Development

| Command | What |
|---|---|
| `python tools/profiles.py lint [--fix]` / `generate` / `check` | plant library |
| `python -m unittest discover -s tools -p 'test_*.py'` | library + importer tests |
| `g++ -std=c++17 -Wall -Wextra -Werror -I src -I generated tests/native/test_bands.cpp -o /tmp/t && /tmp/t` | logic tests (also `test_zones.cpp`) |
| `python tools/check_config.py` | zone/pin rules |
| `python tools/check_sim_portability.py` | Wokwi/Velxio subset |
| `esphome compile sim/soilbot-host.yaml && python -m unittest discover -s tests/e2e -p 'test_*.py'` | end-to-end on the host sim |

CI (`.github/workflows/ci.yml`) runs all of the above, compiles the ESP32-S3 firmware (artifacts attached to each run), and runs the hardware-sim scenarios when a `WOKWI_CLI_TOKEN` repository secret is set. Layout and conventions for contributors and coding agents: [AGENTS.md](AGENTS.md).

### Enabling the hardware-sim job (Wokwi token)

Without a token the `Hardware sim` jobs pass with a "skipped" notice. To turn them on:

1. Sign in at [wokwi.com](https://wokwi.com) and open the [CI dashboard](https://wokwi.com/dashboard/ci). Create a CI token and copy it (it's shown once).
2. Add it to the repo as a secret named exactly `WOKWI_CLI_TOKEN`, either way:
   - **Web:** GitHub → *Settings* → *Secrets and variables* → *Actions* → *New repository secret*.
   - **CLI:** `gh secret set WOKWI_CLI_TOKEN --repo beacrea/SoilBot` (paste the token when prompted, so it stays out of your shell history).
3. Re-run the latest CI run (*Actions* → run → *Re-run all jobs*) or push a commit. The `Hardware sim (bands)` and `Hardware sim (zones)` jobs now boot the firmware in Wokwi and run `sim/hw/scenarios/*.scenario.yaml`; `lcd-great.png` is saved from the `bands` scenario.

Notes: secrets aren't exposed to workflows triggered from forks, so PRs from forks skip these jobs. To run locally instead, install [`wokwi-cli`](https://docs.wokwi.com/wokwi-ci/getting-started), `export WOKWI_CLI_TOKEN=...`, then `esphome compile sim/hw/soilbot-hwsim.yaml && wokwi-cli sim/hw --scenario scenarios/bands.scenario.yaml`. Switching to Velxio is the same flow with a `VELXIO_CLI_TOKEN` secret and `velxio/velxio-ci-action@v1` (paid plan required).

## Home Assistant (optional)

SoilBot runs standalone. To add it to Home Assistant, add to `packages/network.yaml`:

```yaml
api:
  encryption:
    key: !secret api_encryption_key
  reboot_timeout: 0s   # default 15 min reboots the device whenever HA is unreachable
```

## Roadmap

- **Pumps per zone** via a relay board and ESPHome's [sprinkler controller](https://esphome.io/components/sprinkler/): max run times, pump start/stop delays, a daily cap, fail-safe off on boot and on sensor failure. Safety review first; then validate visually in Velxio's greenhouse world.
- History and charts (Home Assistant or a small hub).
- Push bench-calibrated plants back to OpenPlantbook as user plants.

## v1

<img src="https://dl.dropboxusercontent.com/s/xcv0yz72pez8bxv/IMG_20190210_190542.jpg" width="480"/>
<img src="https://dl.dropboxusercontent.com/s/p2ygky6mwlidgq7/soilBot_AnimationA.gif" width="480"/>
<img src="https://dl.dropboxusercontent.com/s/qrigbiz5ptebnbi/soilbot_readout.jpg" width="480"/>

| Visual | Description |
| --- | --- |
|<img src="https://cdn.sparkfun.com//assets/parts/1/1/7/2/2/13975-01.jpg" width="100"/> | [SparkFun RedBoard](https://www.sparkfun.com/products/13975)|
|<img src="https://cdn.sparkfun.com//assets/parts/1/0/6/1/0/13322-01.jpg" width="100"/>| [SparkFun Soil Moisture Sensor](https://www.sparkfun.com/products/13322)|
|<img src="https://images-na.ssl-images-amazon.com/images/I/81yY0y-bzXL._AC_UL115_.jpg" width="100"/>|[20x4 LCD Module](https://www.amazon.com/gp/product/B071FGZX8G)|

The v1 sketch needs the [New LiquidCrystal](https://github.com/fmalpartida/New-LiquidCrystal) library (`LCD.h` + 8-pin `LiquidCrystal_I2C` constructor).

## Other tools
- [Create custom characters for the LCD](https://maxpromer.github.io/LCD-Character-Creator/)

## License
[MIT](LICENSE)
