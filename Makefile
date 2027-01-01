# Entry points for local use and any build system. See README "Development".
PYTHON  ?= python3
ESPHOME ?= esphome
CXX     ?= g++
BUILD   ?= build

.PHONY: help setup lint check test native config e2e firmware qemu hwsim ci clean

help:
	@echo "setup     install Python deps"
	@echo "check     lint + generated/ fresh + config/portability checks"
	@echo "test      Python + native C++ tests"
	@echo "config    esphome config for all four configs"
	@echo "e2e       build host sim + end-to-end tests"
	@echo "firmware  compile ESP32-S3 device + hardware-sim firmware"
	@echo "qemu      boot real ESP32-S3 firmware in Espressif QEMU; all zones through all bands"
	@echo "hwsim     Wokwi scenarios (WOKWI_CLI_TOKEN + wokwi-cli; not in Claude Code cloud: no WebSockets)"
	@echo "ci        check test config e2e firmware qemu (+ hwsim: make ci HWSIM=1)"

setup:
	$(PYTHON) -m pip install -r tools/requirements.txt

secrets.yaml:
	cp secrets.example.yaml secrets.yaml

lint:
	$(PYTHON) tools/profiles.py lint

check: lint
	$(PYTHON) tools/profiles.py check
	$(PYTHON) tools/check_config.py
	$(PYTHON) tools/check_sim_portability.py

native:
	@mkdir -p $(BUILD)
	@for t in bands zones; do \
	  $(CXX) -std=c++17 -Wall -Wextra -Werror -I src -I generated tests/native/test_$$t.cpp -o $(BUILD)/test_$$t && $(BUILD)/test_$$t || exit 1; \
	done

test: native
	$(PYTHON) -m unittest discover -s tools -p 'test_*.py'

config: secrets.yaml
	@for f in soilbot.yaml sim/soilbot-host.yaml sim/hw/soilbot-hwsim.yaml sim/qemu/soilbot-qemu.yaml; do \
	  $(ESPHOME) config $$f > /dev/null && echo "config ok: $$f" || exit 1; \
	done

e2e:
	$(ESPHOME) compile sim/soilbot-host.yaml
	$(PYTHON) -m unittest discover -s tests/e2e -p 'test_*.py'

firmware: secrets.yaml
	$(ESPHOME) compile soilbot.yaml
	$(ESPHOME) compile sim/hw/soilbot-hwsim.yaml

# Works anywhere, incl. Claude Code cloud sessions: no token, no WebSocket (first run fetches QEMU from GitHub).
qemu:
	ESPHOME=$(ESPHOME) QEMU_OUT=$(BUILD)/qemu scripts/qemu.sh

# Reuses the hwsim image from `firmware` when run as part of `ci`.
hwsim:
	ESPHOME=$(ESPHOME) PYTHON=$(PYTHON) HWSIM_OUT=$(BUILD)/hwsim scripts/hwsim.sh

ci: check test config e2e firmware qemu
	@if [ "$(HWSIM)" = 1 ]; then HWSIM_SKIP_BUILD=1 $(MAKE) hwsim; fi

clean:
	rm -rf $(BUILD) .esphome sim/.esphome sim/hw/.esphome sim/qemu/.esphome
