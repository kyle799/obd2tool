"""VW TP2.0 recovery (ADR-0038) against the simulator's injected faults (sim.Faults), over the ELM327 path
and the raw CAN link (`--can sim`). Every module and value here is made up; the faults copy what the 2009
Q7's modules did on 2026-12-03 (docs/status.md F25), not any real module's timing."""

import json

import pytest

from obd2tool import cli, kwp, safety, sim, tp20
from obd2tool.canbus import SimBus
from obd2tool.canlink import CanLink
from obd2tool.elm327 import Elm327Link
from obd2tool.errors import LinkError, UnknownOutcome
from obd2tool.isotp import Frame
from obd2tool.tp20 import Report, Timing, Tp20

IDENT = b"SIM-FAULT-PART-1" + bytes(10) + b"SIM FAULTS"      # a 5-frame answer to 1A 9B
FAR = 4102444800.0


def module(**kw):
    return sim.Tp20Module(0x01, 0x740, ident=IDENT, dtcs=[(532, 0x23)], **kw)


def make(how, faults=None, **kw):
    m = module(**kw)
    elm = sim.SimElm327([], [m], faults)
    link = Elm327Link(elm) if how == "elm" else CanLink(SimBus([], elm))
    return link, m, elm


both = pytest.mark.parametrize("how", ["elm", "can"])


def ident_ok(ch):
    assert kwp.identify(ch)["part_number"] == "SIM-FAULT-PART-1"


def frames_sent(elm):
    """The raw frames the tester sent, as hex, wherever they went."""
    return [c for c in elm.sent if not c.startswith("AT") and len(c) <= 16]


# -- channel setup ---------------------------------------------------------------------------------------

@both
def test_a_setup_ignored_once_is_tried_again(how):
    link, _, _ = make(how, sim.Faults(ignore_setups=1))
    with Tp20(link, 0x01) as ch:
        ident_ok(ch)
        assert ch.stats.setup_retries == 1
    assert [e["event"] for e in ch.report.events] == ["setup answered on a later try"]


@both
def test_a_setup_never_answered_fails_without_noise(how):
    link, _, _ = make(how, sim.Faults(ignore_setups=5))
    with pytest.raises(LinkError, match="no module answered"):
        Tp20(link, 0x01).open()
    assert not tp20.report_for(link).any()       # nothing there: not a recovery, not reported


@both
def test_parameters_unanswered_once_the_setup_is_repeated(how):
    link, _, _ = make(how, sim.Faults(ignore_params=1))
    with Tp20(link, 0x01) as ch:
        ident_ok(ch)
        assert ch.stats.setup_retries == 1 and ch.stats.setup_failed == 0


@both
def test_parameters_never_answered_is_reported_as_a_failed_setup(how):
    link, _, _ = make(how, sim.Faults(ignore_params=5))
    with pytest.raises(LinkError, match="no parameters answer"):
        Tp20(link, 0x01).open()
    assert tp20.report_for(link).module(0x01).setup_failed == 1


def test_a_refused_setup_is_not_tried_again():
    class Refusing(sim.SimElm327):
        def _raw(self, frame):
            if self.header == 0x200:
                return [self._line(0x201, bytes.fromhex("00D6"), False)]
            return super()._raw(frame)

    elm = Refusing([], [module()])
    with pytest.raises(LinkError, match="refused the channel"):
        Tp20(Elm327Link(elm), 0x01).open()
    assert [c for c in elm.sent if c.startswith("01C0")] == ["01C00010000301"]


# -- the module's frames ---------------------------------------------------------------------------------

@both
def test_a_lost_frame_in_the_middle_reopens_and_reads_again(how):
    link, m, _ = make(how, sim.Faults(drop_frames=(2,)))
    with Tp20(link, 0x01) as ch:
        ident_ok(ch)
        s = ch.stats
        assert (s.lost_frames, s.reopened, s.resent_reads, s.recovered, s.gave_up) == (1, 1, 1, 1, 0)
    assert m.requests == [b"\x1a\x9b", b"\x1a\x9b"]
    assert "frames lost" in next(e["detail"] for e in ch.report.events if e["event"] == "lost")


@both
def test_a_lost_last_frame_is_repeated_by_the_module_and_used(how):
    link, m, _ = make(how, sim.Faults(drop_frames=(5,)))
    with Tp20(link, 0x01) as ch:
        ident_ok(ch)
        assert not ch.stats.any() and m.requests == [b"\x1a\x9b"]


@both
def test_frames_lost_every_time_give_up_cleanly(how):
    link, m, _ = make(how, sim.Faults(drop_frames=tuple(range(1, 200, 5))))
    ch = Tp20(link, 0x01).open()
    with pytest.raises(LinkError, match="sent again on a new channel 1 time"):
        kwp.identify(ch)
    assert ch.channel is None and ch.stats.gave_up == 1 and ch.stats.lost_frames == 2
    assert m.requests == [b"\x1a\x9b", b"\x1a\x9b"]       # once, and once again: no more


@both
def test_a_slow_module_with_pending_answers_is_waited_for(how):
    link, m, _ = make(how, sim.Faults(slow_polls=4, pending=3))
    with Tp20(link, 0x01) as ch:
        ident_ok(ch)
        assert not ch.stats.any() and m.requests == [b"\x1a\x9b"]


@both
def test_a_module_slower_than_the_polls_is_given_up_on(how):
    link, m, _ = make(how, sim.Faults(slow_polls=50))
    ch = Tp20(link, 0x01, Timing(polls=5)).open()
    with pytest.raises(LinkError, match="no answer from module"):
        kwp.identify(ch)
    assert ch.stats.silent == 2 and ch.stats.gave_up == 1 and len(m.requests) == 2


@both
def test_a_module_that_repeats_its_frame_unanswered_closes_and_the_read_recovers(how):
    # The Q7's modules repeated a frame twice without our ACK, then closed: here every copy is lost.
    link, m, _ = make(how, sim.Faults(drop_frames=(5, 6, 7)))
    with Tp20(link, 0x01) as ch:
        ident_ok(ch)
        assert ch.stats.closed_by_module == 1 and ch.stats.recovered == 1


@both
def test_a_module_closing_the_channel_after_a_read_is_reopened_with_its_session(how):
    link, m, _ = make(how, sim.Faults(close_on=(3,)), needs_session=True)
    with Tp20(link, 0x01) as ch:
        # refused, 10 89, then 1A 9B: closed; reopened, the session again, 1A 9B again
        assert kwp.with_session(ch, kwp.identify)["part_number"] == "SIM-FAULT-PART-1"
        assert ch.stats.closed_by_module == 1 and ch.stats.recovered == 1
    assert m.requests == [b"\x1a\x9b", b"\x10\x89", b"\x1a\x9b", b"\x10\x89", b"\x1a\x9b"]


# -- our frames and the module's ACKs ---------------------------------------------------------------------

@both
def test_a_lost_ack_sends_our_block_again_and_the_module_uses_it_once(how):
    link, m, elm = make(how, sim.Faults(drop_acks=1, slow_polls=3))
    with Tp20(link, 0x01) as ch:
        ident_ok(ch)
        assert ch.stats.retransmits == 1 and ch.stats.reopened == 0
    assert m.requests == [b"\x1a\x9b"]
    if how == "elm":
        assert frames_sent(elm).count("1000021A9B") == 2       # same sequence number both times


@both
def test_a_frame_that_never_arrived_is_sent_again(how):
    link, m, _ = make(how, sim.Faults(lose_frames=1))
    with Tp20(link, 0x01) as ch:
        ident_ok(ch)
        assert ch.stats.retransmits == 1 and m.requests == [b"\x1a\x9b"]


@both
def test_a_late_ack_is_taken_without_sending_again(how):
    link, m, _ = make(how, sim.Faults(late_acks=1, slow_polls=3))
    with Tp20(link, 0x01) as ch:
        ident_ok(ch)
        assert not ch.stats.any()


@both
def test_no_ack_after_every_retransmission_reopens_then_gives_up(how):
    link, m, _ = make(how, sim.Faults(lose_frames=100))
    ch = Tp20(link, 0x01).open()
    with pytest.raises(LinkError):
        kwp.identify(ch)
    s = ch.stats
    assert s.retransmits == 4 and s.no_ack == 2 and s.reopened == 1 and s.gave_up == 1 and m.requests == []


class ScriptedLink:
    def __init__(self, script):
        self.script, self.sent = list(script), []

    def _raw_frames(self, send_id, rx_filter, frame, timeout_ms):
        self.sent.append(frame.hex(" ").upper())
        lines = self.script.pop(0) if self.script else []
        return [Frame(int(ln[:3], 16), bytes.fromhex(ln[4:])) for ln in lines]


def test_an_ack_naming_an_earlier_frame_sends_the_block_again_from_there():
    payload = bytes.fromhex("22F187F189F18AF18C")        # a UDS read in two frames (block size 2)
    script = [["201 00 D0 00 03 40 07 01"], ["300 A1 02 8A FF 4A FF"],
              [], ["300 B1"],                             # the module got the first frame only
              ["300 B2", "300 10 00 03 7F 22 11"], []]
    link = ScriptedLink(script)
    ch = Tp20(link, 0x01, report=Report()).open()
    assert ch.request_uds(payload) == bytes.fromhex("7F2211")
    assert link.sent[2:6] == ["20 00 09 22 F1 87 F1 89", "11 F1 8A F1 8C", "11 F1 8A F1 8C", "B1"]
    assert ch.stats.retransmits == 1


# -- changes are never sent twice -------------------------------------------------------------------------

def grant():
    return safety.Grant("clear-codes", "test", FAR)


@both
def test_a_change_whose_channel_closes_is_unknown_and_not_sent_again(how):
    link, m, _ = make(how, sim.Faults(close_on=(1,)))
    ch = Tp20(link, 0x01).open()
    with pytest.raises(UnknownOutcome, match="was not sent again"):
        kwp.clear_dtcs(ch, grant())
    assert m.requests == [b"\x14\xff\x00"] and m.dtcs == []        # carried out, once
    assert ch.stats.unknown_outcome == 1 and ch.stats.resent_reads == 0 and ch.stats.reopened == 0


@both
def test_a_change_without_an_ack_is_not_sent_again(how):
    link, m, elm = make(how, sim.Faults(lose_frames=1))
    ch = Tp20(link, 0x01, Timing(polls=3)).open()
    with pytest.raises(UnknownOutcome):
        kwp.clear_dtcs(ch, grant())
    assert m.requests == [] and m.dtcs and ch.stats.retransmits == 0
    if how == "elm":
        assert frames_sent(elm).count("10000314FF00") == 1


@both
def test_a_change_with_a_lost_ack_still_gets_its_answer(how):
    link, m, _ = make(how, sim.Faults(drop_acks=1))
    with Tp20(link, 0x01) as ch:
        kwp.clear_dtcs(ch, grant())
    assert m.requests == [b"\x14\xff\x00"] and m.dtcs == [] and ch.stats.retransmits == 0


@both
def test_a_change_on_a_closed_channel_is_not_sent(how):
    link, m, _ = make(how, sim.Faults(close_on=(1,)))
    ch = Tp20(link, 0x01).open()
    ident_ok(ch)                                       # closed after the read; the read recovered
    ch.channel = None                                  # and now the module dropped it again
    with pytest.raises(LinkError, match="the change was not sent"):
        kwp.clear_dtcs(ch, grant())
    assert b"\x14\xff\x00" not in m.requests


# -- keep-alive and timing --------------------------------------------------------------------------------

@both
def test_unanswered_channel_tests_end_the_channel_and_the_next_read_reopens(how):
    link, m, _ = make(how)
    ch = Tp20(link, 0x01, Timing(keepalive_s=-1)).open()
    link_faults = sim.Faults(silent_tests=2)
    (link.t if how == "elm" else link.bus.elm).faults = link_faults
    ch.keepalive()
    assert ch.channel is None and ch.stats.keepalive_misses == 2 and ch.stats.silent == 1
    ident_ok(ch)
    assert ch.stats.reopened == 1


@both
def test_the_modules_a1_timings_are_honoured(how, monkeypatch):
    link, _, _ = make(how, t1=0x96, t3=0x45, block_size=2)     # T1 22 x 10 ms, T3 5 x 1 ms
    slept = []
    monkeypatch.setattr(tp20.time, "sleep", lambda s: slept.append(s))
    with Tp20(link, 0x01) as ch:
        assert (ch.ack_timeout_ms, ch.frame_gap_ms, ch.channel.block_size) == (220.0, 5.0, 2)
        assert ch.timeout_ms == 70                  # inside the 100 ms our A0 gave the module
        ch.request_uds(bytes.fromhex("22F187F189F18AF18C"))
    assert slept and all(0 < s <= 0.005 for s in slept)


def test_timing_lives_in_one_place():
    t = Timing()
    assert (t.setup_ms, t.setup_tries, t.ack_retries, t.read_resends) == (40, 2, 2, 1)
    assert tp20.data_wait_ms(100, t) == 70 and tp20.data_wait_ms(1000, t) == 150 and tp20.data_wait_ms(10, t) == 40


# -- determinism ------------------------------------------------------------------------------------------

def _random_run(how):
    link, m, elm = make(how, sim.Faults(seed=7, drop_rate=0.05))
    results = []
    with Tp20(link, 0x01) as ch:
        for _ in range(20):
            try:
                ident_ok(ch)
                results.append("ok")
            except LinkError as e:
                results.append(str(e))
    return results, ch.report.to_dict()["modules"], len(m.requests)


@both
def test_seeded_random_loss_is_the_same_every_run_and_never_breaks_the_channel(how):
    first, second = _random_run(how), _random_run(how)
    assert first == second
    assert first[0].count("ok") >= 15 and first[1]["01"]["recovered"] >= 1


# -- the report in the run output, the log and the recording -------------------------------------------

def test_the_run_prints_logs_and_records_what_tp20_needed(monkeypatch, capsys, tmp_path):
    car = sim.practice_car()
    car.faults = sim.Faults(drop_frames=(0,))      # the first frame of the codes answer
    monkeypatch.setattr(sim, "practice_car", lambda: car)
    rec = tmp_path / "rec.json"
    assert cli.main(["--sim", "--record", str(rec), "module-dtc", "--tp20", "01"]) == 0
    out = capsys.readouterr()
    assert "2 code(s)" in out.out
    assert "TP2.0 retries and recoveries this run:" in out.err and "tp20 01: lost frames 1" in out.err
    doc = json.loads(rec.read_text())
    assert doc["tp20"]["modules"]["01"]["recovered"] == 1
    assert [e["event"] for e in doc["tp20"]["events"]][:2] == ["lost", "reopen"]
    assert all("ms" in ex and "took_ms" in ex for ex in doc["exchanges"])
    log = next(line for line in out.err.splitlines() if line.startswith("TP2.0 log: ")).split(": ", 1)[1]
    assert "tp20_summary" in open(log).read().splitlines()[-1]


def test_a_clean_run_reports_nothing(capsys):
    assert cli.main(["--sim", "module-dtc", "--tp20", "01"]) == 0
    assert "TP2.0" not in capsys.readouterr().err
