"""Module discovery (ADR-0008), vehicle-neutral: which modules answer, and what they say they are.

- UDS on 11-bit ids: TesterPresent (3E 00) to each request id in a range; any answer from 0x7XX is a module.
- UDS on 29-bit ids (normal fixed addressing): 18 DA tt F1 for each target address tt.
- UDS on Volvo's 29-bit ids (ADR-0050): 1DD0xxxx for each module number, answer 1C000000 | module << 13 | 0E80.
- VW TP2.0: a channel setup to each address; a module that accepts is there.
The scans send to ids outside the OBD-II range, so each is chosen explicitly (docs/operations.md).
"""

from dataclasses import dataclass, field

from obd2tool import kwp, uds
from obd2tool.errors import LinkError
from obd2tool.link import ObdLink, Target
from obd2tool.tp20 import Tp20, UdsOverTp20

OBD_TX = range(0x7E0, 0x7E8)          # ISO 15765-4 physical request ids
SCAN_TIMEOUT_MS = 100


@dataclass
class Module:
    kind: str                         # "uds", "tp20" (KWP2000) or "tp20-uds" (ADR-0025)
    address: str                      # "7E0/7E8", "18DA10F1/18DAF110", "tp20 01"
    ident: dict[str, str] = field(default_factory=dict)
    error: str | None = None

    def snapshot(self) -> dict:
        return {"id": self.address, "kind": self.kind, **self.ident, **({"error": self.error} if self.error else {})}


def scan_uds11(link: ObdLink, txs=OBD_TX, rx_offset: int | None = None) -> list[Target]:
    """`rx_offset`: listen only on tx + offset instead of any 0x7XX id, for makes whose modules answer
    elsewhere (Stellantis body modules: tx - 0x280, per commaai/opendbc; unverified on a car)."""
    found = []
    for tx in txs:
        if rx_offset is not None and not 0 <= tx + rx_offset <= 0x7FF:
            continue
        rx_filter = "7XX" if rx_offset is None else f"{tx + rx_offset:03X}"
        answers = link.uds_scan(tx, rx_filter, b"\x3e\x00", SCAN_TIMEOUT_MS)
        for rx, msg in sorted(answers.items()):
            if msg[:1] == b"\x7e" or msg[:2] == b"\x7f\x3e":
                found.append(Target(tx, rx))
    return found


def scan_uds29(link: ObdLink, addresses=range(0x100)) -> list[Target]:
    found = []
    for tt in addresses:
        tx = 0x18DA00F1 | (tt << 8)
        answers = link.uds_scan(tx, f"18DAF1{tt:02X}", b"\x3e\x00", SCAN_TIMEOUT_MS)
        for rx, msg in sorted(answers.items()):
            if msg[:1] == b"\x7e" or msg[:2] == b"\x7f\x3e":
                found.append(Target(tx, rx))
    return found


# Volvo module number ranges seen in public sources (ADR-0050, unverified on a car): engine, brakes,
# transmission and hybrid parts at 16xx, the cluster at 18xx, the central module and climate at 1Axx.
VOLVO_RANGES = (range(0x1600, 0x1700), range(0x1800, 0x1900), range(0x1A00, 0x1B00))


def scan_volvo(link: ObdLink, modules=None) -> list[Target]:
    found = []
    for number in modules if modules is not None else (n for r in VOLVO_RANGES for n in r):
        t = Target.volvo(number)
        answers = link.uds_scan(t.tx, f"{t.rx:08X}", b"\x3e\x00", SCAN_TIMEOUT_MS)
        msg = answers.get(t.rx, b"")
        if msg[:1] == b"\x7e" or msg[:2] == b"\x7f\x3e":
            found.append(t)
    return found


def identify_uds(link: ObdLink, targets: list[Target], dids: list[uds.DidDef]) -> list[Module]:
    return [Module("uds", str(t), uds.identify(link, t, dids)) for t in targets]


def scan_tp20(link: ObdLink, addresses=range(0x01, 0x80)) -> list[Module]:
    found = []
    for addr in addresses:
        ch = Tp20(link, addr)
        try:
            ch.open()
        except LinkError:
            continue
        m = Module("tp20", f"tp20 {addr:02X}")
        try:
            m.ident = kwp.with_session(ch, kwp.identify)
        except kwp.KwpNegative as e:
            if e.code != 0x11:
                m.error = f"1A 9B: {e}"
            else:  # no KWP identification: the module may speak UDS inside TP2.0 (ADR-0025)
                m.kind = "tp20-uds"
                try:
                    m.ident = uds.identify(UdsOverTp20(ch), None, uds.load_dids())
                except (LinkError, uds.NegativeResponse) as e2:
                    m.error = f"UDS 22: {e2}"
                if not m.ident and not m.error:
                    m.error = "1A 9B: serviceNotSupported; no UDS identifier answered"
        except LinkError as e:
            m.error = f"1A 9B: {e}"
        finally:
            ch.close()
        found.append(m)
    return found
