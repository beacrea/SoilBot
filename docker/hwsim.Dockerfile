# Reproducible toolchain for `make hwsim` (and the rest of `make ci`) in any build system.
#   docker build -f docker/hwsim.Dockerfile -t soilbot-ci .
#   docker run --rm -e WOKWI_CLI_TOKEN -v "$PWD:/src" -w /src soilbot-ci make hwsim
# Mount a volume at /root/.cache/esphome to keep the ESP-IDF toolchain between builds.
FROM python:3.12-slim-bookworm

ARG WOKWI_CLI_VERSION=v0.29.1

RUN apt-get update \
 && apt-get install -y --no-install-recommends git curl ca-certificates make g++ \
 && rm -rf /var/lib/apt/lists/*

# Static binary from the official GitHub release (pinned; bump ARG to upgrade).
RUN curl -fsSL -o /usr/local/bin/wokwi-cli \
      "https://github.com/wokwi/wokwi-cli/releases/download/${WOKWI_CLI_VERSION}/wokwi-cli-linuxstatic-x64" \
 && chmod +x /usr/local/bin/wokwi-cli \
 && wokwi-cli --short-version

COPY tools/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# The repo is bind-mounted at runtime and may be owned by another uid.
RUN git config --global --add safe.directory '*'
