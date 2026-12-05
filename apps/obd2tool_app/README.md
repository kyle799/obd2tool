# obd2tool_app: the obd2tool app (Flutter; Linux first)

A scan screen over `obd2tool serve` (ADR-0051). Build and test from the repo root, in the container:
`make app-test`, `make app-linux`. Run with `make serve` (or `make serve SIM=1`) going, then
`build/linux/x64/release/bundle/obd2tool_app`. Settings: `OBD2TOOL_API`, `OBD2TOOL_BS_URL`
(docs/configuration.md). The laptop kiosk: `apps/linux/kiosk/install.sh` (docs/operations.md).
