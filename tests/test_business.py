"""End-to-end business transactions: accounts, balances, statements with
touchdown, transfers (single, instant, scheduled), standing orders,
Verification of Payee and TAN media."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from tests.fints_client import Client, Response, binary, pain001, raw_value, value
from tests.fixtures import ALICE_GIRO, ALICE_SAVINGS, CAROL_GIRO, ERIKA, PENDING_PAYEE, UNAVAILABLE_PAYEE, UNKNOWN_PAYEE, make_server

PAIN = "urn?:iso?:std?:iso?:20022?:tech?:xsd?:pain.001.001.09"
CAMT = "urn?:iso?:std?:iso?:20022?:tech?:xsd?:camt.052.001.08"
XSD = Path(__file__).parent / "xsd"


def session(server, login: str = "alice") -> Client:
    client = Client(server, login=login, function="921")
    client.synchronise()
    response = client.login_with_tan()
    assert {"0900", "3076"} & set(response.codes()), response.returns()
    return client


def order(segment: str, iban: str, pain: bytes, extra: str = "") -> str:
    return f"{segment}+{iban}:DEMODEFFXXX+{PAIN}+{binary(pain)}{extra}"


def authorise(client: Client, response: Response, tan: str = "123456") -> Response:
    assert "0030" in response.codes(), response.returns()
    reference = value(response.one("HITAN"), 4)
    return client.send(f"HKTAN:7+2++++{reference}+N", tan=tan)


def balance(client: Client, iban: str = ALICE_GIRO) -> Decimal:
    hisal = client.send(f"HKSAL:7+{iban}:DEMODEFFXXX+N").one("HISAL")
    amount = Decimal(value(hisal, 5, 1).replace(",", "."))
    return amount if value(hisal, 5, 0) == "C" else -amount


def xsd_valid(document: bytes, schema: str) -> bool:
    """Whether ``document`` is valid against ``schema``; True when xmllint or the schema
    is not available (tests/test_formats.py reports those validations as skipped)."""
    if shutil.which("xmllint") is None or not (XSD / schema).is_file():
        return True
    with tempfile.NamedTemporaryFile(suffix=".xml") as handle:
        handle.write(document)
        handle.flush()
        result = subprocess.run(["xmllint", "--noout", "--nonet", "--schema", str(XSD / schema), handle.name], capture_output=True, check=False)
    return result.returncode == 0


class AccountsTest(unittest.TestCase):
    def test_sepa_accounts(self) -> None:
        server, _ = make_server()
        client = session(server)
        for version in (1, 2, 3):
            response = client.send(f"HKSPA:{version}")
            hispa = response.one("HISPA")
            self.assertEqual(value(hispa, 1, 2), str(version))
            self.assertEqual([value(hispa, i, 1) for i in (2, 3)], [ALICE_GIRO, ALICE_SAVINGS])

    def test_balance_versions_and_values(self) -> None:
        server, _ = make_server()
        client = session(server)
        for version in (7, 8):
            hisal = client.send(f"HKSAL:{version}+{ALICE_GIRO}:DEMODEFFXXX+N").one("HISAL")
            self.assertEqual(value(hisal, 1, 2), str(version))
            self.assertEqual((value(hisal, 5, 0), value(hisal, 5, 1)), ("C", "1000,"))
            self.assertEqual((value(hisal, 6, 0), value(hisal, 6, 1)), ("D", "5,"))  # pending entries
            self.assertEqual(value(hisal, 7, 0), "500,")  # Kreditlinie

    def test_foreign_account_and_all_accounts(self) -> None:
        server, _ = make_server()
        client = session(server)
        self.assertIn("BIZ-02", str(client.send(f"HKSAL:7+{CAROL_GIRO}:DEMODEFFXXX+N").returns()))
        self.assertIn("9380", client.send(f"HKSAL:7+{ALICE_GIRO}:DEMODEFFXXX+J").codes())


class StatementTest(unittest.TestCase):
    def test_mt940_pages_with_touchdown(self) -> None:
        server, _ = make_server()
        client = session(server)
        pages, token = [], ""
        while True:
            response = client.send(f"HKKAZ:7+{ALICE_GIRO}:DEMODEFFXXX+N++++{token}")
            pages.append(raw_value(response.one("HIKAZ"), 2).decode("latin-1"))
            if "3040" not in response.codes():
                break
            token = response.params("3040")[0]
        self.assertEqual([p.count(":61:") for p in pages], [2, 2, 1])
        self.assertIn(":60F:C", pages[0])
        self.assertIn("SVWZ+Fünf & Sechs", pages[2])  # DK character set keeps umlauts and "&"

    def test_touchdown_is_bound_to_dialog_and_request(self) -> None:
        server, _ = make_server()
        client = session(server)
        token = client.send(f"HKKAZ:7+{ALICE_GIRO}:DEMODEFFXXX+N").params("3040")[0]
        wrong = client.send(f"HKKAZ:7+{ALICE_GIRO}:DEMODEFFXXX+N+20261101+++{token}")
        self.assertIn("BIZ-03", str(wrong.returns()))

    def test_period_must_be_ordered(self) -> None:
        server, _ = make_server()
        client = session(server)
        self.assertIn("BIZ-12", str(client.send(f"HKKAZ:7+{ALICE_GIRO}:DEMODEFFXXX+N+20261201+20261101").returns()))

    def test_camt_pages_and_pending_entries(self) -> None:
        server, _ = make_server()
        client = session(server)
        documents, token, pending = [], "", None
        while True:
            response = client.send(f"HKCAZ:1+{ALICE_GIRO}:DEMODEFFXXX+{CAMT}+N++++{token}")
            hicaz = response.one("HICAZ")
            documents.append(raw_value(hicaz, 4))
            if "3040" not in response.codes():
                pending = raw_value(hicaz, 5)
                break
            token = response.params("3040")[0]
        self.assertEqual(len(documents), 3)
        self.assertIn(b"<Sts><Cd>PDNG</Cd></Sts>", pending)
        for document in [*documents, pending]:
            self.assertTrue(xsd_valid(document, "camt.052.001.08.xsd"))

    def test_camt_descriptor_must_be_offered(self) -> None:
        server, _ = make_server()
        client = session(server)
        old = "urn?:iso?:std?:iso?:20022?:tech?:xsd?:camt.052.001.02"
        self.assertIn("BIZ-10", str(client.send(f"HKCAZ:1+{ALICE_GIRO}:DEMODEFFXXX+{old}+N").returns()))


class TransferTest(unittest.TestCase):
    def test_transfer_with_vop_match_and_tan(self) -> None:
        server, _ = make_server()
        client = session(server)
        pain = pain001(ALICE_GIRO, "Erika Mustermann", ERIKA, "12.50")
        first = client.send("HKVPP:1+x", order("HKCCS:1", ALICE_GIRO, pain), "HKTAN:7+4+HKCCS")
        self.assertTrue({"0025", "3091", "0030"} <= set(first.codes()))
        self.assertEqual(value(first.one("HIVPP"), 7, 4), "RCVC")
        done = authorise(client, first)
        self.assertIn("0020", done.codes())
        self.assertEqual(balance(client), Decimal("987.50"))

    def test_vop_close_match_needs_confirmation(self) -> None:
        server, _ = make_server()
        client = session(server)
        pain = pain001(ALICE_GIRO, "mustermann, erika", ERIKA, "10.00")
        first = client.send("HKVPP:1+x", order("HKCCS:1", ALICE_GIRO, pain), "HKTAN:7+4+HKCCS")
        self.assertTrue({"3090", "3945"} <= set(first.codes()))
        hivpp = first.one("HIVPP")
        self.assertEqual((value(hivpp, 7, 2), value(hivpp, 7, 4)), ("Erika Mustermann", "RVMC"))
        self.assertTrue(value(hivpp, 8))  # Aufklärungstext
        vop_id = raw_value(hivpp, 2)
        second = client.send(f"HKVPA:1+{binary(vop_id)}", order("HKCCS:1", ALICE_GIRO, pain), "HKTAN:7+4+HKCCS")
        self.assertIn("0020", authorise(client, second).codes())
        reused = client.send(f"HKVPA:1+{binary(vop_id)}", order("HKCCS:1", ALICE_GIRO, pain), "HKTAN:7+4+HKCCS")
        self.assertIn("BIZ-14", str(reused.returns()))

    def test_vop_order_must_not_change(self) -> None:
        server, _ = make_server()
        client = session(server)
        pain = pain001(ALICE_GIRO, "Somebody Else", ERIKA, "10.00")
        vop_id = raw_value(client.send("HKVPP:1+x", order("HKCCS:1", ALICE_GIRO, pain), "HKTAN:7+4+HKCCS").one("HIVPP"), 2)
        changed = pain001(ALICE_GIRO, "Somebody Else", ERIKA, "11.00")
        response = client.send(f"HKVPA:1+{binary(vop_id)}", order("HKCCS:1", ALICE_GIRO, changed), "HKTAN:7+4+HKCCS")
        self.assertIn("BIZ-15", str(response.returns()))

    def test_vop_results(self) -> None:
        server, _ = make_server()
        client = session(server)
        for name, iban, result, reason in [
            ("Somebody Else", ERIKA, "RVNM", ""),
            ("Unerreichbar AG", UNAVAILABLE_PAYEE, "RVNA", "AB11"),
            ("Online-Shop", UNKNOWN_PAYEE, "RVNA", "AG03"),
        ]:
            with self.subTest(result):
                response = client.send("HKVPP:1+x", order("HKCCS:1", ALICE_GIRO, pain001(ALICE_GIRO, name, iban, "1.00")), "HKTAN:7+4+HKCCS")
                hivpp = response.one("HIVPP")
                self.assertEqual((value(hivpp, 7, 4), value(hivpp, 7, 5)), (result, reason))

    def test_vop_not_possible(self) -> None:
        server, _ = make_server()
        client = session(server)
        pain = pain001(ALICE_GIRO, "Kaputt GmbH", "DE56999543210001000005", "1.00")
        response = client.send("HKVPP:1+x", order("HKCCS:1", ALICE_GIRO, pain), "HKTAN:7+4+HKCCS")
        self.assertTrue({"9250", "3945"} <= set(response.codes()))
        self.assertFalse(response.find("HITAN"))

    def test_vop_pending_and_polling(self) -> None:
        server, _ = make_server()
        client = session(server)
        pain = pain001(ALICE_GIRO, "Max Mustermann GmbH", PENDING_PAYEE, "3.00")
        first = client.send("HKVPP:1+x", order("HKCCS:1", ALICE_GIRO, pain), "HKTAN:7+4+HKCCS")
        self.assertTrue({"3093", "3945"} <= set(first.codes()))
        hivpp = first.one("HIVPP")
        self.assertEqual(value(hivpp, 2), "")
        polling_id = raw_value(hivpp, 4)
        poll = client.send(f"HKVPP:1+x+{binary(polling_id)}")
        self.assertIn("3094", poll.codes())
        vop_id = raw_value(poll.one("HIVPP"), 2)
        self.assertEqual(value(poll.one("HIVPP"), 7, 4), "RCVC")
        final = client.send(f"HKVPA:1+{binary(vop_id)}", order("HKCCS:1", ALICE_GIRO, pain), "HKTAN:7+4+HKCCS")
        self.assertIn("0020", authorise(client, final).codes())

    def test_vop_pain002_report(self) -> None:
        server, _ = make_server(vop_report="pain002")
        client = session(server)
        pain = pain001(ALICE_GIRO, "Somebody Else", ERIKA, "1.00")
        descriptor = "urn?:iso?:std?:iso?:20022?:tech?:xsd?:pain.002.001.10"
        hivpp = client.send(f"HKVPP:1+{descriptor}", order("HKCCS:1", ALICE_GIRO, pain), "HKTAN:7+4+HKCCS").one("HIVPP")
        report = raw_value(hivpp, 6)
        self.assertIn(b"<TxSts>RVNM</TxSts>", report)
        self.assertTrue(xsd_valid(report, "pain.002.001.10.xsd"))

    def test_vop_required(self) -> None:
        server, _ = make_server(vop_required=True)
        client = session(server)
        response = client.send(order("HKCCS:1", ALICE_GIRO, pain001(ALICE_GIRO, "Erika Mustermann", ERIKA, "1.00")), "HKTAN:7+4+HKCCS")
        self.assertIn("9076", response.codes())

    def test_tan_needs_hktan_and_one_order_per_message(self) -> None:
        server, _ = make_server()
        client = session(server)
        pain = pain001(ALICE_GIRO, "Erika Mustermann", ERIKA, "1.00")
        self.assertIn("SCA-05", str(client.send(order("HKCCS:1", ALICE_GIRO, pain)).returns()))
        two = client.send(order("HKCCS:1", ALICE_GIRO, pain), order("HKCCS:1", ALICE_GIRO, pain), "HKTAN:7+4+HKCCS")
        self.assertIn("9953", two.codes())

    def test_internal_transfer_credits_the_other_account(self) -> None:
        server, _ = make_server()
        client = session(server)
        pain = pain001(ALICE_GIRO, "Alice", ALICE_SAVINGS, "100.00")
        authorise(client, client.send(order("HKCCS:1", ALICE_GIRO, pain), "HKTAN:7+4+HKCCS"))
        self.assertEqual(balance(client, ALICE_SAVINGS), Decimal("150.00"))

    def test_insufficient_funds_and_bad_documents(self) -> None:
        server, _ = make_server()
        client = session(server)
        too_much = pain001(ALICE_GIRO, "Erika Mustermann", ERIKA, "2000.00")
        self.assertIn("BIZ-11", str(client.send(order("HKCCS:1", ALICE_GIRO, too_much), "HKTAN:7+4+HKCCS").returns()))
        other_debtor = pain001(ALICE_SAVINGS, "Erika Mustermann", ERIKA, "1.00")
        self.assertIn("BIZ-06", str(client.send(order("HKCCS:1", ALICE_GIRO, other_debtor), "HKTAN:7+4+HKCCS").returns()))
        broken = client.send(order("HKCCS:1", ALICE_GIRO, b"<Document/>"), "HKTAN:7+4+HKCCS")
        self.assertIn("BIZ-05", str(broken.returns()))

    def test_psd2_exemption_below_threshold(self) -> None:
        server, _ = make_server()
        client = session(server, "carol")
        small = client.send(order("HKCCS:1", CAROL_GIRO, pain001(CAROL_GIRO, "Erika Mustermann", ERIKA, "20.00", debtor_name="Carol")), "HKTAN:7+4+HKCCS")
        self.assertTrue({"3076", "0020"} <= set(small.codes()))
        large = client.send(order("HKCCS:1", CAROL_GIRO, pain001(CAROL_GIRO, "Erika Mustermann", ERIKA, "40.00", debtor_name="Carol")), "HKTAN:7+4+HKCCS")
        self.assertIn("0030", large.codes())


class InstantAndScheduledTest(unittest.TestCase):
    def test_instant_payment_and_status(self) -> None:
        server, _ = make_server()
        client = session(server)
        pain = pain001(ALICE_GIRO, "Erika Mustermann", ERIKA, "5.00", instant=True)
        done = authorise(client, client.send(order("HKIPZ:2", ALICE_GIRO, pain), "HKTAN:7+4+HKIPZ"))
        hiipz = done.one("HIIPZ")
        self.assertEqual(value(hiipz, 4), "7")
        status = client.send(f"HKIPS:1+{ALICE_GIRO}:DEMODEFFXXX+{PAIN}+{value(hiipz, 2)}")
        self.assertEqual(value(status.one("HIIPS"), 7), "7")

    def test_instant_rules(self) -> None:
        server, _ = make_server()
        client = session(server)
        over = pain001(ALICE_GIRO, "Erika Mustermann", ERIKA, "1001.00", instant=True)
        self.assertIn("BIZ-08", str(client.send(order("HKIPZ:1", ALICE_GIRO, over), "HKTAN:7+4+HKIPZ").returns()))
        normal = pain001(ALICE_GIRO, "Erika Mustermann", ERIKA, "1.00")
        self.assertIn("BIZ-05", str(client.send(order("HKIPZ:1", ALICE_GIRO, normal), "HKTAN:7+4+HKIPZ").returns()))

    def test_scheduled_submit_list_delete(self) -> None:
        server, _ = make_server()
        client = session(server)
        pain = pain001(ALICE_GIRO, "Erika Mustermann", ERIKA, "7.00", date="2026-12-10")
        submitted = authorise(client, client.send(order("HKCSE:1", ALICE_GIRO, pain), "HKTAN:7+4+HKCSE"))
        order_id = value(submitted.one("HICSE"), 2)
        listing = client.send(f"HKCSB:2+{ALICE_GIRO}:DEMODEFFXXX+{PAIN}")
        hicsb = listing.one("HICSB")
        self.assertEqual(value(hicsb, 5), order_id)
        self.assertEqual(raw_value(hicsb, 4), pain)
        deleted = authorise(client, client.send(f"HKCSL:1+{ALICE_GIRO}:DEMODEFFXXX+++{order_id}", "HKTAN:7+4+HKCSL"))
        self.assertIn("0020", deleted.codes())
        self.assertFalse(client.send(f"HKCSB:2+{ALICE_GIRO}:DEMODEFFXXX+{PAIN}").find("HICSB"))

    def test_scheduled_date_rules(self) -> None:
        server, _ = make_server()
        client = session(server)
        today = pain001(ALICE_GIRO, "Erika Mustermann", ERIKA, "7.00", date="2026-12-04")
        self.assertIn("BIZ-07", str(client.send(order("HKCSE:1", ALICE_GIRO, today), "HKTAN:7+4+HKCSE").returns()))


class StandingOrderTest(unittest.TestCase):
    def test_create_list_change_delete(self) -> None:
        server, _ = make_server()
        client = session(server)
        pain = pain001(ALICE_GIRO, "Erika Mustermann", ERIKA, "25.00")
        created = authorise(client, client.send(order("HKCDE:1", ALICE_GIRO, pain, "+20270101:M:1:1"), "HKTAN:7+4+HKCDE"))
        order_id = value(created.one("HICDE"), 2)
        hicdb = client.send(f"HKCDB:1+{ALICE_GIRO}:DEMODEFFXXX+{PAIN}").one("HICDB")
        self.assertEqual((value(hicdb, 5), value(hicdb, 6, 1)), (order_id, "M"))
        changed_pain = pain001(ALICE_GIRO, "Erika Mustermann", ERIKA, "30.00")
        changed = authorise(client, client.send(order("HKCDN:1", ALICE_GIRO, changed_pain, f"++{order_id}+20270115:M:3:15"), "HKTAN:7+4+HKCDN"))
        self.assertEqual(value(changed.one("HICDN"), 2), order_id)
        deleted = authorise(client, client.send(f"HKCDL:1+{ALICE_GIRO}:DEMODEFFXXX++++{order_id}+20270115:M:3:15", "HKTAN:7+4+HKCDL"))
        self.assertIn("0020", deleted.codes())
        self.assertFalse(client.send(f"HKCDB:1+{ALICE_GIRO}:DEMODEFFXXX+{PAIN}").find("HICDB"))

    def test_turnus_must_be_offered(self) -> None:
        server, _ = make_server()
        client = session(server)
        pain = pain001(ALICE_GIRO, "Erika Mustermann", ERIKA, "25.00")
        response = client.send(order("HKCDE:1", ALICE_GIRO, pain, "+20270101:M:13:1"), "HKTAN:7+4+HKCDE")
        self.assertIn("DE-06", str(response.returns()))


class TanMediaTest(unittest.TestCase):
    def test_media_list(self) -> None:
        server, _ = make_server()
        client = session(server)
        hitab = client.send("HKTAB:5+0+A").one("HITAB")
        self.assertEqual((value(hitab, 3, 0), value(hitab, 3, 13), value(hitab, 3, 14)), ("M", "Alice Handy", "+49 *** ****123"))


if __name__ == "__main__":
    unittest.main()
