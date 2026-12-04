"""Senders, receivers and module dependencies on a bus (ADR-0046). The DBC snippet, the sender rules and the
captures here are SYNTHETIC: made up for the tests, they model no vehicle. `sim-swap` is the packaged made-up
engine-swap model. The committed opendbc file is loaded as it is (every row unverified)."""

from pathlib import Path

import pytest

from obd2tool import busdeps, busmsg, cli, dbc

SOURCE = "synthetic: test DBC snippet"

# Synthetic. ECU sends one message; BRK names its sender and a receiver list with a placeholder in it; the
# CLU and BODY messages name no sender (XXX and Vector__XXX); CLU_1's signal names no receiver.
SNIPPET = '''VERSION ""

BU_: ECU BRK

BO_ 256 ECU_1: 2 ECU
 SG_ RPM : 0|16@1+ (0.25,0) [0|16383] "rpm" BRK,CLU

BO_ 257 BRK_1: 2 BRK
 SG_ SPEED : 0|8@1+ (1,0) [0|255] "km/h" ECU,XXX,CLU
 SG_ TQ_REQ : 8|8@1+ (1,0) [0|255] "%" ECU
 SG_ LAMP : 8|1@1+ (1,0) [0|1] "" Vector__XXX

BO_ 258 CLU_1: 1 XXX
 SG_ IMMO : 0|1@1+ (1,0) [0|1] "" XXX

BO_ 259 BODY_2: 1 Vector__XXX
 SG_ TEMP : 0|8@1+ (1,-40) [-40|215] "degC" ECU

BA_ "GenMsgCycleTime" BO_ 257 20;
'''

RULES = '''source = "synthetic: test rules"
[[rule]]
prefix = "CLU_"
module = "CLU"
[[rule]]
prefix = "BODY"
module = ""
'''


@pytest.fixture
def rules(tmp_path):
    p = tmp_path / "rules.toml"
    p.write_text(RULES)
    return dbc.load_sender_rules(p)


def test_dbc_keeps_senders_and_receivers_without_placeholders():
    m = {x.name: x for x in dbc.parse(SNIPPET).messages}
    assert (m["ECU_1"].sender, m["BRK_1"].sender, m["CLU_1"].sender, m["BODY_2"].sender) == ("ECU", "BRK", "", "")
    assert [s.receivers for s in m["BRK_1"].signals] == [["ECU", "CLU"], ["ECU"], []]
    assert m["CLU_1"].signals[0].receivers == []


def test_import_writes_named_and_inferred_senders(rules):
    text, _ = dbc.to_toml(dbc.parse(SNIPPET), "synthetic", SOURCE, sender_rules=rules)
    defs = busmsg.parse(text)
    by = {m.name: m for m in defs.messages}
    assert (by["ECU_1"].sender, by["ECU_1"].sender_inferred) == ("ECU", False)
    assert (by["CLU_1"].sender, by["CLU_1"].sender_inferred) == ("CLU", True)       # from the rule
    assert by["BODY_2"].sender == ""                                                  # rule says unknown
    assert by["BRK_1"].receivers() == ("ECU", "CLU")
    assert "2 messages name theirs in the DBC, 1 inferred from the message name, 1 unknown" in text
    plain, _ = dbc.to_toml(dbc.parse(SNIPPET), "synthetic", SOURCE)                    # no rules: no inference
    assert "sender_inferred" not in plain


def test_bad_sender_and_receiver_keys_are_refused(tmp_path):
    msg = ('vehicle = "t"\nsource = "s"\n[[message]]\nid = 1\nname = "m"\nlength = 1\nsource = "s"\n'
           'verified = false\n')
    with pytest.raises(busmsg.BadDefinition, match="sender_inferred"):
        busmsg.parse(msg + "sender_inferred = true\n")
    with pytest.raises(busmsg.BadDefinition, match="receivers"):
        busmsg.parse(msg + '[[message.signal]]\nname = "s"\nstart = 0\nwidth = 1\nreceivers = "ECU"\n')
    bad = tmp_path / "bad.toml"
    bad.write_text('source = "s"\n[[rule]]\nmodule = "X"\n')
    with pytest.raises(dbc.DbcError, match="prefix"):
        dbc.load_sender_rules(bad)


def test_deps_of_a_module(rules):
    defs = busmsg.parse(dbc.to_toml(dbc.parse(SNIPPET), "synthetic", SOURCE, sender_rules=rules)[0])
    d = busdeps.deps(defs, "ECU")
    assert [m.name for m in d.sends] == ["ECU_1"]
    assert {s: [(i.message.name, i.signals) for i in v] for s, v in d.receives.items()} == {
        "BRK": [("BRK_1", ("BRK_1.SPEED", "BRK_1.TQ_REQ"))], "": [("BODY_2", ("BODY_2.TEMP",))]}
    assert {s: [i.message.name for i in v] for s, v in d.possible.items()} == {"CLU": ["CLU_1"]}
    receives, possible = d.lost(["CLU"])
    assert receives == {} and list(possible) == ["CLU"]
    assert busdeps.modules(defs)["CLU"] == {"sends": 1, "inferred": 1, "reads": 2}


# --- the committed VW PQ import (opendbc, unverified) ---
def test_vw_pq_engine_inputs_per_opendbc():
    defs = busmsg.load("vw-jetta-tdi-2013-opendbc")
    d = busdeps.deps(defs, "Motor")
    assert {m.name for m in d.sends if not m.sender_inferred} == {"Motor_2", "Motor_3", "Motor_5"}
    assert {m.name for m in d.sends if m.sender_inferred} == {"Motor_1", "Motor_6", "Motor_7", "Motor_Momente",
                                                              "Motor_Flexia", "Motor_NOX"}
    named = {s: {i.message.name: len(i.signals) for i in v} for s, v in d.receives.items()}
    assert named == {"ABS": {"Bremse_1": 4}, "Transmission": {"Getriebe_1": 6}}
    assert all(not m.verified for m in defs.messages)
    assert "Kombi_1" in {i.message.name for i in d.possible["KOMBI"]}
    assert all(m.sender_inferred for m in defs.messages if m.sender and m.name not in
               ("Motor_2", "Motor_3", "Motor_5", "Getriebe_1", "Bremse_1", "SWA_1"))
    receives, possible = d.lost(["ABS", "KOMBI"])
    assert list(receives) == ["ABS"] and len(possible["ABS"]) == 8 and len(possible["KOMBI"]) == 3


def test_reimport_rule_file_is_the_committed_one():
    rules = dbc.load_sender_rules(Path(__file__).parents[1] / "src/obd2tool/data/bus-senders/vw-pq.toml")
    assert rules.module("Motor_Bremse") == "" and rules.module("Motor_1") == "Motor"
    assert rules.module("Bremse_3") == "ABS" and rules.module("GRA") == ""


# --- the made-up engine ECU ---
@pytest.fixture
def swap():
    return busmsg.load("sim-swap")


def test_sim_swap_is_marked_synthetic(swap):
    assert "synthetic" in swap.source and all(m.source == "synthetic" and not m.verified for m in swap.messages)


def test_sim_engine_sets_a_fault_after_n_missing_cycles(swap):
    frames, engine = busdeps.swap_traffic(swap, "sim_engine", 10)
    assert engine.faults == {} and engine.active() == []
    assert set(engine.expected) == {0x1A0, 0x320, 0x440}
    frames, engine = busdeps.swap_traffic(swap, "sim_engine", 2, absent=["sim_abs"], limit=3)
    assert engine.faults == {}                                       # not yet: 2 of 3 cycles
    frames, engine = busdeps.swap_traffic(swap, "sim_engine", 5, absent=["sim_abs", "sim_cluster"], limit=3)
    assert engine.faults == {"Sim_Brake_1": 3, "Sim_Cluster_1": 3}
    last = swap.latest(frames)
    assert last["Sim_Engine_1.fault"] == "input missing" and last["Sim_Engine_1.missing_inputs"] == 2
    assert 0x1A0 not in {f.can_id for f in frames}


def test_sim_engine_fault_stays_stored_when_the_input_returns(swap):
    engine = busdeps.SimEngine(swap, "sim_engine", 2, busdeps.SWAP_FAULT, busdeps.SWAP_COUNT)
    present = [m for m in swap.messages if m.sender not in ("sim_engine", "sim_gearbox")]
    for _ in range(2):
        for m in present:
            engine.on_frame(m.id, m.encode({}))
        engine.cycle()
    assert engine.active() == ["Sim_Gearbox_1"]
    for m in swap.messages:
        engine.on_frame(m.id, m.encode({}))
    out = engine.cycle()
    assert engine.active() == [] and engine.faults == {"Sim_Gearbox_1": 2}
    assert swap.decode(out[0].can_id, out[0].data)["Sim_Engine_1.fault"] == "none"


# --- the command line ---
def test_cli_deps(capsys):
    assert cli.main(["bus", "deps", "sim-swap"]) == 0
    assert "sim_engine" in capsys.readouterr().out
    assert cli.main(["bus", "deps", "sim-swap", "--module", "sim_engine"]) == 0
    out = capsys.readouterr().out
    assert "1A0 Sim_Brake_1 (every 10 ms): vehicle_speed, torque_reduction" in out
    assert "from sim_body (sender inferred from the message names):" in out and "5A0 Sim_Body_1" in out
    assert cli.main(["bus", "deps", "sim-swap", "--module", "sim_engine", "--missing", "sim_abs"]) == 0
    out = capsys.readouterr().out
    assert "Without sim_abs" in out and "Sim_Brake_1" in out and "Sim_Cluster_1" not in out
    assert cli.main(["bus", "deps", "vw-jetta-tdi-2013-opendbc", "--module", "Motor", "--missing", "ABS"]) == 0
    assert "1A0 Bremse_1 (cycle not given): BR1_ASR_Anf" in capsys.readouterr().out
    assert cli.main(["bus", "deps", "sim-swap", "--module", "nope"]) == 2
    assert cli.main(["bus", "deps", "sim-practice"]) == 1


def test_cli_record_and_diff_the_swap(tmp_path, capsys):
    full, cut = tmp_path / "full.log", tmp_path / "cut.log"
    assert cli.main(["--sim", "--can", "sim", "bus", "record", "--sim-model", "swap", "--out", str(full)]) == 0
    assert cli.main(["--sim", "--can", "sim", "bus", "record", "--sim-model", "swap", "--sim-missing",
                     "sim_gearbox", "--out", str(cut)]) == 0
    assert "faults: Sim_Gearbox_1" in capsys.readouterr().err
    assert cli.main(["bus", "diff", str(full), str(cut)]) == 0
    out = capsys.readouterr().out
    assert "440  only in the first capture" in out and "280  byte 2: new values 01" in out
    assert cli.main(["bus", "decode", str(cut), "--defs", "sim-swap"]) == 0
    assert "Sim_Engine_1.fault       input missing" in capsys.readouterr().out


def test_cli_import_dbc_with_sender_rules(tmp_path, capsys):
    src, out, rules = tmp_path / "t.dbc", tmp_path / "t.toml", tmp_path / "r.toml"
    src.write_text(SNIPPET)
    rules.write_text(RULES)
    assert cli.main(["bus", "import-dbc", str(src), "--source", SOURCE, "--out", str(out),
                     "--sender-rules", str(rules)]) == 0
    assert busmsg.load(str(out)).by_id[258].sender_inferred
