"""The generated C tables (ADR-0027): compiled, then every entry decoded in C and compared with Python."""

import random
import shutil
import subprocess

import pytest

from obd2tool import cgen, cli
from obd2tool.pids import NO_DATA, NOT_SUPPORTED, load_catalog

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "obd2tool_pids.h"
/* stdin: "index hexdata" per line -> "status raw value" and, for bits, " name=value" per field. */
int main(void) {
    char hex[64]; int idx;
    while (scanf("%d %63s", &idx, hex) == 2) {
        uint8_t data[32]; size_t n = 0;
        if (strcmp(hex, "-") != 0)
            for (; hex[2 * n]; n++) { unsigned b; sscanf(hex + 2 * n, "%2x", &b); data[n] = (uint8_t)b; }
        const obd2tool_pid_t *p = &OBD2TOOL_PIDS[idx];
        int64_t raw = 0; double value = 0;
        int st = obd2tool_decode(p, data, n, &raw, &value);
        printf("%d %lld %.17g", st, (long long)raw, value);
        if (st == OBD2TOOL_OK && p->kind == OBD2TOOL_BITS)
            for (int i = 0; i < p->n_fields; i++) {
                uint32_t v;
                const obd2tool_field_t *f = &OBD2TOOL_FIELDS[p->first_field + i];
                if (obd2tool_field(f, (uint64_t)raw, &v)) printf(" %s=%u", f->name, v);
            }
        printf("\n");
    }
    return 0;
}
"""


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    if not shutil.which("gcc"):
        pytest.skip("no gcc (run through `make test`)")
    d = tmp_path_factory.mktemp("cgen")
    (d / "obd2tool_pids.h").write_text(cgen.generate())
    (d / "harness.c").write_text(HARNESS)
    subprocess.run(["gcc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-o", str(d / "harness"),
                    str(d / "harness.c")], check=True, capture_output=True, text=True)
    return d / "harness"


def _defs():
    catalog = load_catalog()
    return [d for pid in sorted(catalog.by_pid) for d in catalog.by_pid[pid]]


def test_header_names_every_entry_and_the_data_digest():
    text = cgen.generate()
    defs = _defs()
    assert f"#define OBD2TOOL_N_PIDS {len(defs)}" in text
    assert cgen.data_digest() in text
    assert all(f'"{d.name}"' in text for d in defs)
    assert cgen.generate() == text   # the same data gives the same header


def test_c_decoder_agrees_with_python_on_every_entry(binary):
    rng = random.Random(1)
    defs = _defs()
    cases = []
    for i, d in enumerate(defs):
        size = d.start + d.bytes
        samples = [bytes(size), bytes([0xFF] * size), b"", bytes(max(0, size - 1))]
        samples += [bytes(rng.randrange(256) for _ in range(size + rng.randrange(3))) for _ in range(12)]
        cases += [(i, s) for s in samples]
    stdin = "".join(f"{i} {s.hex() or '-'}\n" for i, s in cases)
    out = subprocess.run([str(binary)], input=stdin, capture_output=True, text=True, check=True).stdout
    lines = out.splitlines()
    assert len(lines) == len(cases)
    checked = {"linear": 0, "raw": 0, "bits": 0}
    for (i, data), line in zip(cases, lines):
        d = defs[i]
        status, raw, value, *fields = line.split()
        expected = d.decode(data)
        if expected is None:
            assert status == "1", (d.name, data.hex())
        elif expected == NOT_SUPPORTED and d.present_bit is not None and not (data[0] >> d.present_bit) & 1:
            assert status == "2", (d.name, data.hex())
        elif expected == NO_DATA and d.no_data_bit is not None:
            assert status == "3", (d.name, data.hex())
        else:
            assert status == "0", (d.name, data.hex())
            chunk = data[d.start:d.start + d.bytes]
            assert int(raw) == int.from_bytes(chunk, "big", signed=d.signed)
            if d.kind == "linear":
                assert float(value) == pytest.approx(expected, rel=1e-12, abs=1e-12)
            elif d.kind == "bits":
                assert dict(f.split("=") for f in fields) == {f.name: str(v) for f, v in d.decode_fields(data)}
            checked[d.kind] += 1
    assert all(checked.values())


def test_gen_c_command_writes_the_header(tmp_path, capsys):
    out = tmp_path / "pids.h"
    assert cli.main(["gen-c", "--out", str(out)]) == 0
    assert out.read_text() == cgen.generate()
    assert cli.main(["gen-c"]) == 0
    assert capsys.readouterr().out == cgen.generate()
