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

Four layers, each catching different bugs. **In Claude Code cloud sessions, use 1 and 2** (`make e2e`, `make qemu`); Wokwi needs a WebSocket, which cloud sessions can't open, so run 3 from Claude Code on your own computer.

1. **Host simulator (open source, no hardware).** `sim/soilbot-host.yaml` compiles the real zone packages for Linux with ESPHome's [host platform](https://esphome.io/components/host/). Sliders replace the ADC and the LCD is mirrored as text. `tools/sim_dashboard.py` serves the browser GUI above (ESPHome's `web_server` isn't available on host, so the dashboard uses the native API). `tests/e2e` drives the same build in CI.
2. **ESP32-S3 in QEMU (open source, runs anywhere).** `make qemu` boots the *real* ESP32-S3 firmware in [Espressif's QEMU](https://github.com/espressif/qemu) (pinned, checksum-verified, downloaded to `.cache/qemu` on first use). QEMU doesn't emulate the S3's ADC, so [`sim/qemu/soilbot-qemu.yaml`](sim/qemu/soilbot-qemu.yaml) swaps each zone's sensor for a scripted mV sequence. The run passes when the firmware boots exactly once (no crash or watchdog loop) and every zone logs all four bands. There's no I²C device in QEMU, so the LCD is reported as failed and skipped; LCD content is covered by layers 1 and 3. Results: `build/qemu/serial.log`, `build/qemu/junit.xml`. Runs in GitHub Actions too.
3. **Hardware simulator (Wokwi).** [`sim/hw/`](sim/hw/) holds an ESP32-S3 + LCD2004 + slide-pot circuit (`diagram.json`), `wokwi.toml` and scenarios that run the actual firmware image. Open `sim/hw` with the [Wokwi VS Code extension](https://docs.wokwi.com/vscode/getting-started) after `esphome compile sim/hw/soilbot-hwsim.yaml`. Wokwi is free for open-source and personal use; its core isn't open source.
4. **Velxio** ([AGPLv3](https://github.com/davidmonterocrespo24/velxio), self-hostable) reads the same `wokwi.toml`, `diagram.json` and scenarios, so it's a drop-in alternative CI runner (`velxio/velxio-ci-action@v1`). Its CI needs a paid plan; the free plan has no CI minutes. Its 3D *Worlds* greenhouse (plants that droop or drown) is a great fit for testing pump logic later, though it appears to be a hosted feature rather than part of the self-hosted build. `tools/check_sim_portability.py` keeps `sim/hw` inside the subset both tools support.

*Not yet:* SimulIDE (ESP32 support is experimental: GPIO/I2C only) and Renode (ESP32-S3 peripherals would need custom models).

What no simulator covers: soil physics, the 5 V pull-up problem the level shifter solves, and relay/pump electrical behaviour. That's bench work.

## Development

Everything has a `make` target, so any build system can run it:

| Command | What |
|---|---|
| `make setup` | install Python deps (`tools/requirements.txt`) |
| `make check` | plant lint, `generated/` fresh, zone/pin rules, Wokwi/Velxio portability |
| `make test` | Python tests + native C++ tests (`tests/native`) |
| `make config` | `esphome config` for device, host-sim and hardware-sim configs |
| `make e2e` | build the host sim + end-to-end tests |
| `make firmware` | compile ESP32-S3 device and hardware-sim firmware |
| `make qemu` | boot the real ESP32-S3 firmware in QEMU; all zones through all bands |
| `make hwsim` | Wokwi hardware-sim scenarios (see below; not in Claude Code cloud sessions) |
| `make ci` | check, test, config, e2e, firmware, qemu; add `HWSIM=1` to include Wokwi |

Plant library commands (`python tools/profiles.py lint [--fix] | generate | check | list`) are covered under [Plant library](#plant-library).

GitHub Actions (`.github/workflows/ci.yml`) runs everything except `hwsim` and attaches the firmware images (`firmware.factory.bin` for USB, `firmware.ota.bin` for OTA) to each run. The hardware-sim scenarios run in your own builds instead. Layout and conventions for contributors and coding agents: [AGENTS.md](AGENTS.md).

### Wokwi hardware-sim (from your own computer or build agents)

Run this from Claude Code on your computer, or from a build agent with direct internet. Claude Code **cloud** sessions can't run it: their proxy doesn't support WebSockets, which is how `wokwi-cli` talks to Wokwi. Storing the token there doesn't change that. On your computer, set `WOKWI_CLI_TOKEN` as a normal environment variable.


`make hwsim` (which calls [`scripts/hwsim.sh`](scripts/hwsim.sh)) first runs token-free checks (portability and `wokwi-cli lint`, which validates every part and pin in `diagram.json`), then compiles `sim/hw/soilbot-hwsim.yaml`, boots the image in Wokwi and runs every `sim/hw/scenarios/*.scenario.yaml`. It writes results to `build/hwsim/`: `junit.xml` for your CI's test report, plus each scenario's CLI log, serial log and screenshots (e.g. `bands-lcd-great.png`). Exit codes: `0` passed, `1` a scenario failed or timed out, `2` setup problem (missing token, CLI or image).

**One-time setup**
1. Sign in at [wokwi.com](https://wokwi.com), open the [CI dashboard](https://wokwi.com/dashboard/ci), create a CI token and copy it (it's shown once).
2. Store it in **your build system's secret store** and expose it to the job as the environment variable `WOKWI_CLI_TOKEN`. Don't commit it and don't echo it in build logs.
3. Give build agents the toolchain, either way:
   - **Docker (recommended):** `docker build -f docker/hwsim.Dockerfile -t soilbot-ci .` gives you Python deps, `make`, `g++` and a pinned `wokwi-cli` release. Run with `docker run --rm -e WOKWI_CLI_TOKEN -v "$PWD:/src" -w /src soilbot-ci make hwsim`, and mount a volume at `/root/.cache/esphome` so the ESP-IDF toolchain is downloaded once.
   - **Bare agents:** `make setup`, then put the `wokwi-cli` binary from [its releases](https://github.com/wokwi/wokwi-cli/releases) on `PATH` (or point `WOKWI_CLI` at it).
4. Agents need **direct** outbound HTTPS to `wokwi.com` (simulation; `wokwi-cli` doesn't support HTTP proxies) plus, for the firmware build, `github.com`, `dl.espressif.com`, `components.espressif.com` and `components-file.espressif.com` (ESP-IDF toolchain and components).

**Pipeline step** (pseudo-config; adapt to your system):
```sh
make firmware                     # or reuse an image from an earlier stage:
HWSIM_SKIP_BUILD=1 make hwsim     # needs WOKWI_CLI_TOKEN in the environment
# publish build/hwsim/junit.xml as test results, build/hwsim/* as artifacts
```

Options: `make hwsim` runs all scenarios; `scripts/hwsim.sh bands` runs one. `HWSIM_TIMEOUT_MS` sets the per-scenario budget (default 120000). `HWSIM_ALLOW_SKIP=1` exits 0 when no token is present, for builds of untrusted branches that shouldn't see the secret. Velxio CI reads the same `sim/hw` files; switching runners means replacing the `wokwi-cli` call in `scripts/hwsim.sh` with `velxio-cli` (needs a paid Velxio plan).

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
