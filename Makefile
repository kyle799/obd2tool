# Everything runs in a container (ADR-0001). Nothing is installed on the host.
IMAGE    ?= obd2tool-dev
DEVICE   ?= $(firstword $(wildcard /dev/serial/by-id/*))
DATA_DIR ?= $(HOME)/.local/share/obd2tool
ARGS     ?= info
DOCKER_RUN = docker run --rm -v $(CURDIR):/work:Z -w /work

# `make sim` with no ARGS: a baseline of the practice car, every module of it.
SIM_ARGS = $(if $(filter undefined file,$(origin ARGS)),baseline --label practice --uds11 700-7FF --tp20 01-7F,$(ARGS))
# `make eec4` with no ARGS: how to run the Bronco II's self-test.
EEC4_ARGS = $(if $(filter undefined file,$(origin ARGS)),howto,$(ARGS))

.PHONY: build test run sim can bus fw eec4 gen-c compare provenance profile shell ports serve app-image app-test app-linux kiosk-lint relay-up relay-down app-android

build:
	docker build -q -t $(IMAGE) . >/dev/null

test: build
	$(DOCKER_RUN) $(IMAGE) python -m pytest -q

# make run ARGS="dtc"   (DEVICE=/dev/ttyUSB0 to pick another adapter)
run: build
	@test -n "$(DEVICE)" || { echo "No adapter found in /dev/serial/by-id/. Plug it in, or set DEVICE=."; exit 1; }
	@mkdir -p $(DATA_DIR)
	$(DOCKER_RUN) -it --device $(realpath $(DEVICE)):/dev/obd \
	  --group-add $(shell stat -c %g $(realpath $(DEVICE))) --user $(shell id -u):$(shell id -g) \
	  -v $(DATA_DIR):/data:Z -e OBD2TOOL_DATA_DIR=/data -e OBD2TOOL_PORT=/dev/obd \
	  $(IMAGE) python -m obd2tool $(ARGS)

# make sim ARGS="clear-codes"   Practice on the built-in simulated car: no adapter, nothing connected.
# Everything it writes goes to $(DATA_DIR)/sim, apart from real vehicles' data.
sim: build
	@mkdir -p $(DATA_DIR)/sim
	$(DOCKER_RUN) -i $$([ -t 0 ] && echo -t) --user $(shell id -u):$(shell id -g) \
	  -v $(DATA_DIR):/data:Z -e OBD2TOOL_DATA_DIR=/data \
	  $(IMAGE) python -m obd2tool --sim $(SIM_ARGS)

# make can CAN=can0 ARGS="info"   The raw CAN link (ADR-0028): a SocketCAN interface instead of the adapter.
# Bring the interface up first (ip link set can0 up type can bitrate 500000). Host network: SocketCAN needs it.
# make can CAN=can0 ARGS="bus record --seconds 30"   records traffic, receive only (ADR-0029).
CAN ?= can0
can: build
	@mkdir -p $(DATA_DIR)
	$(DOCKER_RUN) -i $$([ -t 0 ] && echo -t) --network host --user $(shell id -u):$(shell id -g) \
	  -v $(DATA_DIR):/data:Z -e OBD2TOOL_DATA_DIR=/data \
	  $(IMAGE) python -m obd2tool --can $(CAN) $(ARGS)

# make bus ARGS="summary /data/captures/FILE.log"   (no adapter needed; also diff, decode, start-check, defs, check)
bus: build
	@mkdir -p $(DATA_DIR)
	$(DOCKER_RUN) --user $(shell id -u):$(shell id -g) -v $(DATA_DIR):/data:Z -e OBD2TOOL_DATA_DIR=/data \
	  $(IMAGE) python -m obd2tool bus $(ARGS)

# make fw ARGS="info /data/firmware/FILE.bin"   Firmware and calibration files, offline (ADR-0042); also
# ARGS="compare A B", ARGS="convert SRC DST". Keep the files in $(DATA_DIR)/firmware, outside the repo.
fw: build
	@mkdir -p $(DATA_DIR)/firmware
	$(DOCKER_RUN) --user $(shell id -u):$(shell id -g) -v $(DATA_DIR):/data:Z -e OBD2TOOL_DATA_DIR=/data \
	  $(IMAGE) python -m obd2tool fw $(ARGS)
# make eec4 ARGS="decode KOEO 11 10 11"   Ford EEC-IV self-test codes, offline (ADR-0041); also codes, howto,
# decode KOEO --pulses /data/FILE.csv. No adapter.
eec4: build
	@mkdir -p $(DATA_DIR)
	$(DOCKER_RUN) --user $(shell id -u):$(shell id -g) -v $(DATA_DIR):/data:Z \
	  $(IMAGE) python -m obd2tool eec4 $(EEC4_ARGS)

# make gen-c [OUT=build/obd2tool_pids.h]   The C header with the PID tables, for firmware (ADR-0027).
OUT ?= build/obd2tool_pids.h
gen-c: build
	@mkdir -p $(dir $(OUT))
	$(DOCKER_RUN) --user $(shell id -u):$(shell id -g) $(IMAGE) python -m obd2tool gen-c --out $(OUT)

# make compare ARGS="/data/snapshots/OLD.json /data/snapshots/NEW.json"   (no adapter needed)
compare: build
	$(DOCKER_RUN) -v $(DATA_DIR):/data:Z $(IMAGE) python -m obd2tool compare $(ARGS)

# make provenance ARGS="add /data/snapshots/NEW.json --label q7"   (no adapter needed; ARGS="show")
provenance: build
	@mkdir -p $(DATA_DIR)
	$(DOCKER_RUN) --user $(shell id -u):$(shell id -g) -v $(DATA_DIR):/data:Z -e OBD2TOOL_DATA_DIR=/data \
	  $(IMAGE) python -m obd2tool provenance $(ARGS)

# make profile ARGS='name-field NAME --tp20 01 1 1 "WHAT IT IS" --verified'   (no adapter needed)
# Findings go to $(DATA_DIR)/vehicles/NAME.toml, outside the repo (ADR-0022). ARGS="list", "show NAME", "check".
profile: build
	@mkdir -p $(DATA_DIR)
	$(DOCKER_RUN) --user $(shell id -u):$(shell id -g) -v $(DATA_DIR):/data:Z -e OBD2TOOL_DATA_DIR=/data \
	  $(IMAGE) python -m obd2tool profile $(ARGS)

shell: build
	$(DOCKER_RUN) -it $(IMAGE) bash

ports:
	@ls -l /dev/serial/by-id/ 2>/dev/null || echo "No USB serial devices."

# make serve [SIM=1] [SERVE_PORT=8765]   The app's local API (ADR-0051): reads only, on 127.0.0.1 only.
# Takes the adapter if one is plugged in; without one it still starts (the app shows "No adapter").
# The kiosk's service runs this and starts it again when it exits (the app's "Find adapter").
SERVE_PORT ?= 8765
serve: build
	@mkdir -p $(DATA_DIR)
	$(DOCKER_RUN) --name obd2tool-serve -p 127.0.0.1:$(SERVE_PORT):8765 --user $(shell id -u):$(shell id -g) \
	  --label battle_station.name="obd2tool serve" \
	  --label battle_station.description="Local API for the obd2tool app (reads only, this machine only)" \
	  $(if $(and $(DEVICE),$(if $(SIM),,y)),--device $(realpath $(DEVICE)):/dev/obd --group-add $(shell stat -c %g $(realpath $(DEVICE))) -e OBD2TOOL_PORT=/dev/obd) \
	  -v $(DATA_DIR):/data:Z -e OBD2TOOL_DATA_DIR=/data \
	  $(IMAGE) python -m obd2tool $(if $(SIM),--sim) serve --host 0.0.0.0 --port 8765

# The app (ADR-0051): Flutter in its own build image; the package cache lives in a Docker volume.
APP_IMAGE ?= obd2tool-app-dev
APP_RUN = docker run --rm -v $(CURDIR):/work:Z -v obd2tool-pub-cache:/pub-cache -e PUB_CACHE=/pub-cache $(APP_IMAGE)
APP_RUN_GRADLE = docker run --rm -v $(CURDIR):/work:Z -v obd2tool-pub-cache:/pub-cache -e PUB_CACHE=/pub-cache \
  -v obd2tool-gradle:/root/.gradle $(APP_IMAGE)
APP_OWN = chown -R $(shell id -u):$(shell id -g) /work/apps/obd2tool_app
app-image:
	docker build -q -t $(APP_IMAGE) apps >/dev/null

app-test: app-image
	$(APP_RUN) sh -c 'flutter pub get >/dev/null && flutter analyze && flutter test; s=$$?; $(APP_OWN); exit $$s'

# make app-linux   The Linux build: apps/obd2tool_app/build/linux/x64/release/bundle/obd2tool_app
app-linux: app-image
	$(APP_RUN) sh -c 'flutter pub get >/dev/null && flutter build linux --release; s=$$?; $(APP_OWN); exit $$s'

# make app-android [WORKSTATION=100.x.y.z]   The Android build (ADR-0052), with the workstation's tailnet address
# built in as the default (from tailscale0 here; never committed):
# apps/obd2tool_app/build/app/outputs/flutter-apk/app-release.apk. Gradle's cache: the volume obd2tool-gradle.
WORKSTATION ?= $(TAILNET_IP)
app-android: app-image
	$(APP_RUN_GRADLE) sh -c 'flutter pub get >/dev/null && flutter build apk --release \
	  --dart-define=OBD2TOOL_WORKSTATION=$(WORKSTATION); s=$$?; $(APP_OWN); exit $$s'

# make kiosk-lint   ShellCheck on the kiosk scripts (its own image; GPL-3.0, a dev tool only, ADR-0051)
kiosk-lint:
	docker run --rm -v $(CURDIR)/apps/linux/kiosk:/m:ro,Z koalaman/shellcheck:v0.10.0 \
	  /m/install.sh /m/kiosk-entry /m/kernel-install-95-obd2tool-kiosk.install

# make relay-up / relay-down   The phone relay and the scan API on the workstation's tailnet address (ADR-0052),
# long-running (apps/relay/compose.yml). The tool reaches the phone's adapter at socket://127.0.0.1:8767:
# make run DEVICE= ARGS="--port socket://127.0.0.1:8767 dtc" needs --network host, so use `make relay-run`.
TAILNET_IP ?= $(shell ip -4 -o addr show tailscale0 2>/dev/null | awk '{print $$4}' | cut -d/ -f1)
RELAY_COMPOSE = OBD2TOOL_TAILNET_IP=$(TAILNET_IP) OBD2TOOL_UID=$(shell id -u) OBD2TOOL_GID=$(shell id -g) \
  docker compose -f apps/relay/compose.yml
relay-up: build
	@test -n "$(TAILNET_IP)" || { echo "No tailnet address (tailscale0). Is Tailscale up?"; exit 1; }
	@mkdir -p $(DATA_DIR)
	$(RELAY_COMPOSE) up -d

relay-down:
	$(RELAY_COMPOSE) down

# make relay-run ARGS="dtc"   Any command through the phone's adapter, at a terminal (approvals work as usual)
relay-run: build
	@mkdir -p $(DATA_DIR)
	$(DOCKER_RUN) -it --network host --user $(shell id -u):$(shell id -g) \
	  -v $(DATA_DIR):/data:Z -e OBD2TOOL_DATA_DIR=/data -e OBD2TOOL_PORT=socket://127.0.0.1:8767 \
	  $(IMAGE) python -m obd2tool $(ARGS)
