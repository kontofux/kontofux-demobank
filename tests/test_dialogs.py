"""End-to-end dialog flows: anonymous, synchronisation, login with SCA,
decoupled approval, PIN errors, dialog errors and fault injection."""

from __future__ import annotations

import unittest

from demobank.trace import TraceStore
from tests.fints_client import Client, binary, pain001, value
from tests.fixtures import make_server


def logged_in(server, login: str = "alice", function: str = "921") -> Client:
    client = Client(server, login=login, function=function)
    client.synchronise()
    response = client.login_with_tan()
    assert "0900" in response.codes() or "3076" in response.codes(), response.returns()
    return client


class AnonymousDialogTest(unittest.TestCase):
    def test_bpd_is_sent_when_outdated(self) -> None:
        server, _ = make_server()
        client = Client(server, anonymous=True)
        response = client.init()
        self.assertEqual(response.codes()[:2], ["0010", "0020"])
        for code in ("HIBPA", "HIKOM", "HISHV", "HIPINS", "HISALS", "HIKAZS", "HICAZS", "HIVPPS"):
            self.assertTrue(response.find(code), code)
        self.assertEqual({value(s, 1, 2) for s in response.find("HITANS")}, {"6", "7"})
        hikom = response.one("HIKOM")
        self.assertEqual(value(hikom, 4, 0), "3")
        self.assertTrue(value(hikom, 4, 1).startswith("https://"))
        self.assertEqual(client.end().codes(), ["0100", "0020"])

    def test_current_bpd_is_not_sent_again(self) -> None:
        server, _ = make_server()
        response = Client(server, anonymous=True).init(bpd=1)
        self.assertFalse(response.find("HIBPA"))

    def test_business_transactions_need_a_personal_dialog(self) -> None:
        server, _ = make_server()
        client = Client(server, anonymous=True)
        client.init(bpd=1)
        response = client.send("HKSAL:7+DE14999123450001234567:DEMODEFFXXX+N")
        self.assertIn("9380", response.codes())


class SynchronisationTest(unittest.TestCase):
    def test_new_system_id_and_allowed_methods(self) -> None:
        server, _ = make_server()
        client = Client(server)
        response = client.init(sync=True)
        self.assertTrue(value(response.one("HISYN"), 2))
        self.assertEqual(response.params("3920"), ("999", "921", "946"))
        self.assertFalse(response.find("HIUPD"), "no UPD in a one-step dialog ([PINTAN] B.4.3.3)")

    def test_system_id_zero_without_sync_is_refused(self) -> None:
        server, _ = make_server()
        response = Client(server).init()
        self.assertIn("9391", response.codes())
        self.assertIn("9800", response.codes())

    def test_unknown_system_id_is_refused(self) -> None:
        server, _ = make_server()
        response = Client(server, system_id="NOTOURS1").init()
        self.assertIn("9391", response.codes())


class LoginTest(unittest.TestCase):
    def test_login_with_text_tan(self) -> None:
        server, _ = make_server()
        client = Client(server, function="921")
        client.synchronise()
        first = client.init()
        self.assertIn("0030", first.codes())
        hitan = first.one("HITAN")
        self.assertEqual(value(hitan, 2), "4")
        self.assertIn("123456", value(hitan, 5))
        second = client.send(f"HKTAN:7+2++++{value(hitan, 4)}+N", tan="123456")
        self.assertIn("0900", second.codes())
        self.assertEqual(len(second.find("HIUPD")), 2)
        self.assertTrue(second.find("HIBPA"))

    def test_second_login_needs_no_sca(self) -> None:
        server, _ = make_server()
        client = logged_in(server)
        client.end()
        again = client.init(bpd=1, upd=1)
        self.assertIn("3076", again.codes())
        hitan = again.one("HITAN")
        self.assertEqual((value(hitan, 4), value(hitan, 5)), ("noref", "nochallenge"))

    def test_sca_always(self) -> None:
        server, _ = make_server()
        client = logged_in(server, "carol")
        client.end()
        self.assertIn("0030", client.init().codes())

    def test_wrong_tan_then_right_tan(self) -> None:
        server, _ = make_server()
        client = Client(server, function="921")
        client.synchronise()
        reference = value(client.init().one("HITAN"), 4)
        wrong = client.send(f"HKTAN:7+2++++{reference}+N", tan="000000")
        self.assertIn("9941", wrong.codes())
        right = client.send(f"HKTAN:7+2++++{reference}+N", tan="123456")
        self.assertIn("0900", right.codes())

    def test_hktan_6_works_too(self) -> None:
        server, _ = make_server()
        client = Client(server, function="921")
        client.synchronise()
        response = client.send_raw(client.message([
            "HKIDN:2+280:99912345+alice+" + client.system_id + "+1",
            "HKVVB:3+0+0+0+DemoTestClient+1.0",
            "HKTAN:6+4+HKIDN",
        ], number=1))
        self.assertIn("0030", response.codes())
        self.assertEqual(value(response.one("HITAN"), 1, 2), "6")

    def test_two_step_init_without_hktan_is_refused(self) -> None:
        server, _ = make_server()
        client = Client(server, function="921")
        client.synchronise()
        response = client.init(tan_segment=False)
        self.assertIn("9075", response.codes())
        self.assertIn("9800", response.codes())

    def test_method_not_allowed_for_user(self) -> None:
        server, _ = make_server()
        client = Client(server, login="bob", function="921")
        client.synchronise()
        response = client.init()
        self.assertIn("3920", response.codes())
        self.assertIn("9800", response.codes())
        self.assertEqual(response.params("3920"), ("999", "946"))


class DecoupledTest(unittest.TestCase):
    def test_pending_then_approved(self) -> None:
        server, _ = make_server()
        client = Client(server, login="bob", function="946")
        client.synchronise()
        first = client.init()
        self.assertIn("3955", first.codes())
        reference = value(first.one("HITAN"), 4)
        for _ in range(2):
            poll = client.send(f"HKTAN:7+S++++{reference}+N")
            self.assertIn("3956", poll.codes())
        done = client.send(f"HKTAN:7+S++++{reference}+N")
        self.assertIn("0900", done.codes())
        self.assertEqual(value(done.one("HITAN"), 2), "S")
        self.assertTrue(done.find("HIUPD"))

    def test_rejected_on_the_second_device(self) -> None:
        server, _ = make_server()
        client = Client(server, login="erin", function="946")
        client.synchronise()
        client.init()  # erin needs no login SCA; her payment shows the rejection
        pain = pain001("DE94999123450004567890", "Erika Mustermann", "DE40999543210001000002", "5.00", debtor_name="Erin")
        submitted = client.send(
            "HKVPP:1+x",
            f"HKCCS:1+DE94999123450004567890:DEMODEFFXXX+urn?:iso?:std?:iso?:20022?:tech?:xsd?:pain.001.001.09+{binary(pain)}",
            "HKTAN:7+4+HKCCS",
        )
        self.assertIn("3955", submitted.codes())
        reference = value(submitted.one("HITAN"), 4)
        rejected = client.send(f"HKTAN:7+S++++{reference}+N")
        self.assertIn("9941", rejected.codes())
        self.assertIn("SCA-09", " ".join(r[2] for r in rejected.returns()))


class PinTest(unittest.TestCase):
    def test_wrong_pin_then_lock(self) -> None:
        server, _ = make_server()
        client = Client(server, pin="99999")
        for attempt in range(2):
            response = client.init(sync=True)
            self.assertIn("9942", response.codes(), attempt)
            self.assertIn("9800", response.codes())
        locking = client.init(sync=True)
        self.assertIn("9931", locking.codes())
        self.assertEqual(locking.params("9931"), ("3",))
        client.pin = "12345"
        self.assertIn("9930", client.init(sync=True).codes())

    def test_locked_user(self) -> None:
        server, _ = make_server()
        self.assertIn("9930", Client(server, login="dave").init(sync=True).codes())

    def test_unknown_user_looks_like_a_wrong_pin(self) -> None:
        server, _ = make_server()
        self.assertIn("9942", Client(server, login="nobody").init(sync=True).codes())

    def test_pin_is_masked_in_traces(self) -> None:
        server, _ = make_server()
        client = Client(server, pin="98765")
        response = client.init(sync=True)
        text = "\n".join(response.trace.lines)
        self.assertNotIn("98765", text)
        self.assertIn("*****", text)


class DialogErrorTest(unittest.TestCase):
    def test_wrong_message_number_aborts(self) -> None:
        server, _ = make_server()
        client = logged_in(server)
        client.number += 1
        response = client.send("HKSAL:7+DE14999123450001234567:DEMODEFFXXX+N")
        self.assertEqual([s.code for s in response.segments], ["HNHBK", "HIRMG", "HNHBS"])
        self.assertEqual(response.codes(), ["9800"])
        self.assertIn("DLG-02", response.returns()[0][2])

    def test_dialog_timeout(self) -> None:
        server, clock = make_server()
        client = logged_in(server)
        clock.advance(301)
        response = client.send("HKSAL:7+DE14999123450001234567:DEMODEFFXXX+N")
        self.assertEqual(response.codes(), ["9800"])
        self.assertIn("DLG-10", response.returns()[0][2])

    def test_scenario_expire_after_messages(self) -> None:
        server, _ = make_server()
        client = Client(server, login="gina", function="921")
        client.synchronise()
        client.init()
        client.send("HKTAB:5+0+A")
        response = client.send("HKTAB:5+0+A")
        self.assertIn("DLG-10", response.returns()[0][2])

    def test_unknown_dialog(self) -> None:
        server, _ = make_server()
        client = Client(server, dialog_id="NOPE", number=5)
        response = client.send("HKEND:1+NOPE")
        self.assertIn("DLG-01", response.returns()[0][2])

    def test_syntax_error_gets_the_abort_message(self) -> None:
        server, _ = make_server()
        client = Client(server)
        response = client.send_raw(b"HNHBK:1:3+000000000040+300+0+1'HKIDN:2:2+280")
        self.assertEqual([s.code for s in response.segments], ["HNHBK", "HIRMG", "HNHBS"])
        self.assertEqual(response.codes(), ["9110", "9800"])

    def test_wrong_message_size(self) -> None:
        server, _ = make_server()
        client = Client(server)
        raw = client.message(["HKIDN:2+280:99912345+alice+0+1", "HKVVB:3+0+0+0+DemoTestClient+1.0", "HKSYN:3+0"])
        broken = raw.replace(raw[10:22], b"%012d" % (len(raw) + 1), 1)
        response = client.send_raw(broken)
        self.assertIn("MSG-03", response.returns()[0][2])

    def test_outdated_and_unknown_segment_versions(self) -> None:
        server, _ = make_server()
        client = logged_in(server)
        response = client.send("HKSAL:6+1234567::280:99912345+N", "HKSAL:9+x")
        codes = {r[1] for r in response.returns() if r[0] == "HIRMS"}
        self.assertEqual(codes, {"9180", "9110"})

    def test_hkend_with_wrong_dialog_id(self) -> None:
        server, _ = make_server()
        client = logged_in(server)
        self.assertIn("9210", client.send("HKEND:1+OTHER").codes())

    def test_unregistered_product(self) -> None:
        server, _ = make_server()
        client = Client(server, product="SomethingElse")
        response = client.init(sync=True)
        self.assertTrue({"9078", "3078", "3079", "9800"} <= set(response.codes()))


class FaultTest(unittest.TestCase):
    def test_code_fault_on_second_occurrence(self) -> None:
        server, _ = make_server()
        client = Client(server, login="frank", function="921")
        client.synchronise()
        client.init()
        self.assertIn("0020", client.send("HKSAL:7+DE47999123450005678901:DEMODEFFXXX+N").codes())
        response = client.send("HKSAL:7+DE47999123450005678901:DEMODEFFXXX+N")
        self.assertIn("9010", response.codes())
        self.assertFalse(response.find("HISAL"))

    def test_transport_fault_outcome(self) -> None:
        server, _ = make_server(fault=[{"occurrence": 1, "http_status": 503, "delay_ms": 1}])
        client = Client(server, anonymous=True)
        from demobank.trace import MessageTrace

        outcome = server.handle("demo", client.message(["HKIDN:2+280:99912345+9999999999+0+0", "HKVVB:3+0+0+0+DemoTestClient+1.0"], number=1), MessageTrace("demo", ""))
        self.assertEqual((outcome.http_status, outcome.delay_ms), (503, 1))


class LegacyBankTest(unittest.TestCase):
    def test_restricted_offer_and_signed_responses(self) -> None:
        server, _ = make_server()
        client = Client(server, bank="legacy", login="kim", function="912", blz="99987654")
        client.synchronise()
        response = client.send_raw(client.message([
            f"HKIDN:2+280:99987654+kim+{client.system_id}+1", "HKVVB:3+0+0+0+DemoTestClient+1.0", "HKTAN:6+4+HKIDN",
        ], number=1))
        self.assertIn("3076", response.codes())
        self.assertEqual({value(s, 1, 2) for s in response.find("HITANS")}, {"6"})
        self.assertFalse(response.find("HICAZS"))
        self.assertFalse(response.find("HIVPPS"))
        self.assertTrue(response.find("HNSHK"))
        self.assertTrue(response.find("HNSHA"))


class TraceStoreTest(unittest.TestCase):
    def test_traces_are_written_per_dialog_and_pruned(self) -> None:
        import tempfile
        from pathlib import Path

        server, _ = make_server()
        with tempfile.TemporaryDirectory() as directory:
            store = TraceStore(Path(directory), keep=2)
            for _ in range(3):
                client = Client(server, anonymous=True)
                response = client.init()
                store.commit(response.trace)
            logs = sorted(Path(directory).glob("*.log"))
            self.assertEqual(len(logs), 2)
            self.assertEqual(len(list(Path(directory).glob("*.jsonl"))), 2)


if __name__ == "__main__":
    unittest.main()
