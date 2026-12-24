# ADR-0051: The obd2tool app (Flutter, Linux first), its local API `obd2tool serve`, and a kiosk boot entry on the laptop
Date: 2026-12-05   Status: Proposed

## Context
On 2026-12-05 the owner asked for three apps (Linux, iOS, Android). Later, a phone should connect to an
ELM327 over Bluetooth and reach the tool on the workstation, so that a person can scan a car remotely ("hey
user login with this, and it will connect you here so we can remotely scan via your elm327 Bluetooth"),
with a username and password. On the laptop they want "a minimal boot ... as a kernel option" that goes
straight into the app. The work runs on its own branch in a separate worktree, so it doesn't disturb the
session working on `main`.

The owner's answers to the options put to them:
- one Flutter codebase for the three apps;
- login: "me plus people I invite", with username and password accounts;
- the code lives in this repo, on the `apps` branch;
- "focus on the Linux/laptop build first since that's the one we'll use today": the adapter goes into
  the laptop and the tool runs there, as `make run` does now;
- the laptop's first build: a scan screen over a local API that the phone apps can reuse later.

## Options considered
- **App framework.** Flutter, one codebase (chosen). Native on each platform means three codebases. A web
  app can't use Bluetooth properly on iOS, so the phone side would need a native piece anyway.
- **How the app reaches the tool.** A local HTTP API that runs the tool's own commands (chosen). Linking the
  Python library into the app is impossible on phones. Scraping terminal sessions in Battle Station would
  carry nothing over to the phones.
- **The laptop boot.** A second boot entry with the same kernel, booting a systemd target that runs the app
  full screen in cage, a Wayland kiosk (chosen). A custom kernel or a separate minimal OS image would mean
  a second system to keep up to date, and the adapter, Docker and the repo would have to be set up twice.

## Decision
1. **One Flutter app**, `apps/obd2tool_app`, for Linux, Android and iOS (project id `io.github.kyle799`).
   It builds in its own container (`apps/Dockerfile`, Flutter 3.44.0 pinned; `make app-test`,
   `make app-linux`). It uses `dart:io` only, no packages. The Linux build comes first.
2. **`obd2tool serve`** (`src/obd2tool/serve.py`): an HTTP API with JSON on 127.0.0.1:8765 (`make serve`
   runs it on the host network, bound to 127.0.0.1 only).
   - It runs only the fixed list of the tool's read commands in `serve.COMMANDS`: `info`, `dtc`,
     `ecus --save`, `obd-tests`, `live --count N`, `visit --vehicle NAME`.
   - Each one runs as its own `python -m obd2tool` process, one at a time, and the server passes on its
     output lines. The request therefore goes through `cli.py` and `safety.py` just as at a terminal. The API
     adds no request of its own and changes no command.
   - Changes and approvals are not offered through the API in this version.
   - A request must name a local Host, and a POST must be `application/json`.
   - `POST /api/restart` ends the server, and its service starts it again, picking up an adapter plugged in
     since.
3. **The kiosk boot** (`apps/linux/kiosk/`, installed with `sudo apps/linux/kiosk/install.sh`):
   - Next to each kernel's normal boot entry (BLS) goes a copy titled "obd2tool kiosk", with
     `systemd.unit=obd2tool-kiosk.target`. A kernel-install plugin adds the copy for each new kernel and
     removes it with the kernel. The normal entry stays the default, and the boot menu is shown.
   - The target starts `obd2tool-serve.service` (`make serve`, restarted whenever it exits) and
     `obd2tool-kiosk.service` (cage on tty1 running `/opt/obd2tool-app/obd2tool_app` as the owner). It
     starts no display manager.
   - `OBD2TOOL_BS_URL` in `/etc/obd2tool/kiosk.env` adds a Battle Station button.
4. **Later stages, each with its own ADR first, not built here:**
   - the phone as the Bluetooth bridge: the phone app passes the ELM327's bytes to the workstation (a relay
     transport under `src/obd2tool/transport/`), so the guards, approvals and logs stay on the workstation;
   - **the connection runs over the tailnet first** (the owner, 2026-12-05: "We can use the tail net to
     connect until we need to go over the Internet"). The phone and the laptop reach the workstation at its
     tailnet address, and nothing is published on the internet. That needs a rule in the tailnet policy
     (`~/tailscale/policy.hujson`, the owner's OK);
   - username and password accounts for people the owner invites, and exposure over the internet (the
     Cloudflare tunnel), come when the connection has to leave the tailnet;
   - whose approvals govern a change on an invited person's car.
5. Open-source parts, with their licenses: Flutter and flutter_lints (BSD-3-Clause, the app);
   cirruslabs/docker-images-flutter (MIT, build image only); cage (MIT, the kiosk, installed from Fedora's
   packages); ShellCheck (GPL-3.0, lint only, run from its image, never in the package).

## Consequences
- The laptop gets a scan screen today, and the screen and API carry over to the phone apps.
- The Flutter build image is several GB, a one-time download on each machine that builds the app. The
  bundle (`build/linux/x64/release/bundle`) can be copied to the laptop instead.
- iOS builds need a Mac with Xcode. Keeping the app on an iPhone past 7 days needs Apple's paid developer
  account. iPhones talk only to BLE adapters, not Bluetooth Classic ones.
- `obd2tool serve` has no login. Any process on the laptop can run the listed reads through it while it
  runs (docs/security.md). The relay stage adds accounts before anything leaves the machine.
- The kiosk installer changes the laptop's boot: new BLS entries, a kernel-install plugin, and the boot
  menu shown. `install.sh --remove` takes all of that out again.
- If `main` takes ADR-0051 for something else before this branch merges, this ADR is renumbered at the merge.
