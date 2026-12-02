"""The read-only guard (ADR-0002). Every request to a vehicle passes through `check_obd_request`,
every adapter command through `check_at_command`. Both are allowlists: anything not listed is refused.

Changing either list needs a new ADR and a test (see CLAUDE.md).
"""

from obd2tool.errors import WriteBlocked

# SAE J1979 services that only read.
READ_ONLY_SERVICES = {
    0x01: "current data",
    0x02: "freeze frame data",
    0x03: "stored DTCs",
    0x06: "on-board monitoring test results",
    0x07: "pending DTCs",
    0x09: "vehicle information",
    0x0A: "permanent DTCs",
}

# Services that are refused, with the reason printed to the user.
KNOWN_WRITES = {
    0x04: "clears DTCs, freeze frames and readiness monitors",
    0x08: "requests control of an on-board system or test (active test)",
}

# ELM327 commands that only configure the session or read the adapter. None writes the adapter's
# EEPROM or anything on the vehicle. Compared without spaces, upper case, without the "AT" prefix.
READ_ONLY_AT = {
    "Z",      # reset the adapter
    "WS",     # warm start
    "E0", "E1",  # echo
    "L0", "L1",  # linefeeds
    "S0", "S1",  # spaces
    "H0", "H1",  # headers
    "SP0",    # protocol: automatic
    "DP", "DPN",  # describe protocol
    "I", "@1",  # version, device description
    "RV",     # input voltage
    "AT0", "AT1", "AT2",  # adaptive timing
    "CAF1",   # CAN auto formatting on (the default)
}


def check_obd_request(service: int) -> None:
    if service in READ_ONLY_SERVICES:
        return
    reason = KNOWN_WRITES.get(service, "not on the read-only list")
    raise WriteBlocked(
        f"Refused OBD service 0x{service:02X}: {reason}. This tool is read-only (ADR-0002)."
    )


def check_at_command(cmd: str) -> None:
    body = cmd.replace(" ", "").upper()
    if body.startswith("AT"):
        body = body[2:]
    if body in READ_ONLY_AT:
        return
    raise WriteBlocked(f"Refused adapter command AT{body}: not on the read-only list (ADR-0002).")
