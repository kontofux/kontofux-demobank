"""Tests for the document formats (demobank/formats).

camt.052, pain.002 and the pain.001 fixture are validated against the DK/ISO
schemas in tests/xsd with xmllint when both are available.
"""

from __future__ import annotations

import datetime as dt
import re
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path

from demobank.formats import camt052, iban, mt940, pain001, pain002
from demobank.formats.model import (
    AccountRef,
    Booking,
    CreditTransferOrder,
    DocumentError,
    Party,
    Statement,
    VopResult,
)

XSD_DIR = Path(__file__).parent / "xsd"
XMLLINT = shutil.which("xmllint")
BERLIN = dt.timezone(dt.timedelta(hours=1))

ACCOUNT = AccountRef(
    iban="DE70999123450532013000",
    bic="DEMODEFFXXX",
    currency="EUR",
    owner_name="Erika Mustermann",
    account_number="532013000",
    bank_code="99912345",
)
CREDITOR = Party(name="Max Müller & Söhne", iban="DE88999543210001000011", bic="DEMODEM1001")
DEBIT = Booking(
    entry_ref="E-2026-0001",
    booking_date=dt.date(2026, 11, 30),
    value_date=dt.date(2026, 12, 1),
    amount=Decimal("-1234.50"),
    currency="EUR",
    counterparty=CREDITOR,
    purpose="Rechnung 4711 vom 20.11.2026, Kundennummer 0815 - vielen Dank fuer die schnelle Lieferung",
    end_to_end_id="RE-4711",
    transaction_code="116",
)
CREDIT = Booking(
    entry_ref="E-2026-0002",
    booking_date=dt.date(2026, 12, 1),
    value_date=dt.date(2026, 12, 1),
    amount=Decimal("2500.00"),
    currency="EUR",
    counterparty=Party(name="Arbeitgeber GmbH", iban="DE61999543210001000012"),
    purpose="Gehalt November",
    end_to_end_id=None,
    transaction_code="153",
)
FEE = Booking(
    entry_ref="E-2026-0003",
    booking_date=dt.date(2026, 12, 1),
    value_date=dt.date(2026, 12, 1),
    amount=Decimal("-4.90"),
    currency="EUR",
    counterparty=None,
    purpose="Kontofuehrung",
    transaction_code="805",
)
PENDING = Booking(
    entry_ref="E-2026-0004",
    booking_date=dt.date(2026, 12, 2),
    value_date=dt.date(2026, 12, 2),
    amount=Decimal("-15.00"),
    currency="EUR",
    counterparty=CREDITOR,
    purpose="Vormerkung",
    end_to_end_id="NOTPROVIDED",
    booked=False,
)


def statement(*bookings: Booking) -> Statement:
    return Statement(
        account=ACCOUNT,
        bookings=bookings,
        opening_balance=Decimal("100.00"),
        opening_date=dt.date(2026, 11, 29),
        closing_balance=Decimal("-1239.40"),
        closing_date=dt.date(2026, 12, 2),
        created=dt.datetime(2026, 12, 4, 10, 30, 0, tzinfo=BERLIN),
        message_id="DEMO-20261204-000001",
        from_date=dt.date(2026, 11, 30),
        to_date=dt.date(2026, 12, 2),
        sequence=7,
    )


def xmllint_errors(document: bytes, schema: str) -> str | None:
    """xmllint's complaint about ``document``, or None if it is valid."""
    assert XMLLINT is not None
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "document.xml"
        path.write_bytes(document)
        completed = subprocess.run(
            [XMLLINT, "--noout", "--nonet", "--schema", str(XSD_DIR / schema), str(path)],
            capture_output=True,
            text=True,
            check=False,
        )
    return None if completed.returncode == 0 else completed.stderr


class SchemaAssertions(unittest.TestCase):
    def assert_schema_valid(self, document: bytes, schema: str) -> None:
        if XMLLINT is None:
            self.skipTest("xmllint not installed")
        if not (XSD_DIR / schema).is_file():
            self.skipTest(f"{schema} not in tests/xsd")
        errors = xmllint_errors(document, schema)
        self.assertIsNone(errors, errors)


class IbanTest(unittest.TestCase):
    def test_accepts_valid_ibans(self) -> None:
        valid = ("DE89370400440532013000", "AT611904300234573201", "NO9386011117947", "MT84MALT011000012345MTLCAST001S")
        for value in valid:
            with self.subTest(value=value):
                self.assertTrue(iban.is_valid(value))

    def test_rejects_wrong_check_digits(self) -> None:
        self.assertFalse(iban.is_valid("DE88370400440532013000"))

    def test_rejects_wrong_length_lower_case_and_unknown_country(self) -> None:
        invalid = (
            "DE8937040044053201300",
            "de89370400440532013000",
            "DE89 3704 0044 0532 0130 00",
            "XX89370400440532013000",
        )
        for value in invalid:
            with self.subTest(value=value):
                self.assertFalse(iban.is_valid(value))

    def test_make_de_pads_the_account_number(self) -> None:
        self.assertEqual(iban.make_de("37040044", "532013000"), "DE89370400440532013000")

    def test_make_de_result_is_valid(self) -> None:
        self.assertTrue(iban.is_valid(iban.make_de("99912345", "1")))

    def test_make_de_rejects_bad_input(self) -> None:
        for bank_code, account in (("1234567", "1"), ("12345678", "12345678901"), ("12345678", "12a")):
            with self.subTest(bank_code=bank_code, account=account), self.assertRaises(ValueError):
                iban.make_de(bank_code, account)


class Mt940Test(unittest.TestCase):
    def setUp(self) -> None:
        self.data = mt940.render(statement(DEBIT, CREDIT, FEE, PENDING))
        self.text = self.data.decode(mt940.ENCODING)
        self.lines = self.text.split("\r\n")

    def fields(self) -> list[tuple[str, str]]:
        """(tag, content) with continuation lines joined, as clients parse."""
        body = self.text.removeprefix("\r\n").removesuffix("\r\n-")
        matches = re.finditer(r":(\w+):(.*?)(?=\r\n:|\Z)", body, re.S)
        return [(match[1], match[2].replace("\r\n", "")) for match in matches]

    def test_record_starts_with_crlf_and_ends_with_crlf_dash(self) -> None:
        self.assertTrue(self.data.startswith(b"\r\n:20:"))
        self.assertTrue(self.data.endswith(b"\r\n-"))

    def test_mandatory_fields_in_order(self) -> None:
        tags = [tag for tag, _ in self.fields()]
        self.assertEqual(tags, ["20", "25", "28C", "60F", "61", "86", "61", "86", "61", "86", "62F"])

    def test_pending_bookings_are_left_out(self) -> None:
        self.assertNotIn("Vormerkung", self.text)

    def test_account_and_statement_number(self) -> None:
        fields = dict(self.fields()[:3])
        self.assertEqual(fields["25"], "99912345/532013000")
        self.assertEqual(fields["28C"], "7")
        self.assertEqual(fields["20"], "DEMO-20261204-00")

    def test_balances_with_debit_credit_marks(self) -> None:
        fields = self.fields()
        self.assertEqual(fields[3], ("60F", "C261129EUR100,00"))
        self.assertEqual(fields[-1], ("62F", "D261202EUR1239,40"))

    def test_transaction_lines(self) -> None:
        transactions = [content for tag, content in self.fields() if tag == "61"]
        self.assertEqual(
            transactions,
            [
                "2612011130D1234,50NTRFNONREF//E-2026-0001",
                "2612011201C2500,00NTRFNONREF//E-2026-0002",
                "2612011201D4,90NCHGNONREF//E-2026-0003",
            ],
        )

    def test_structured_remittance_field(self) -> None:
        remittance = [content for tag, content in self.fields() if tag == "86"][0]
        subfields = re.findall(r"\?(\d\d)([^?]*)", remittance)
        self.assertEqual(remittance[:3], "116")
        self.assertEqual(subfields[0], ("00", "SEPA-UEBERWEISUNG"))
        self.assertEqual(subfields[1], ("20", "EREF+RE-4711"))
        self.assertEqual(subfields[2][1][:5], "SVWZ+")
        purpose = "".join(value for code, value in subfields if "21" <= code <= "29" or "60" <= code <= "63")
        self.assertEqual(purpose, "SVWZ+" + DEBIT.purpose)
        self.assertTrue(all(len(value) <= 27 for code, value in subfields if code[0] in "26"))
        self.assertIn(("30", "DEMODEM1001"), subfields)
        self.assertIn(("31", "DE88999543210001000011"), subfields)
        self.assertIn(("32", "Max Müller & Söhne"), subfields)

    def test_name_is_cut_after_54_characters(self) -> None:
        party = Party(name="A" * 60, iban=CREDITOR.iban)
        data = mt940.render(statement(Booking(**{**DEBIT.__dict__, "counterparty": party})))
        joined = data.decode(mt940.ENCODING).replace("\r\n", "")
        self.assertIn("?32" + "A" * 27 + "?33" + "A" * 27 + ":62F:", joined)

    def test_credit_without_end_to_end_id_has_no_eref(self) -> None:
        remittance = [content for tag, content in self.fields() if tag == "86"][1]
        self.assertTrue(remittance.startswith("153?00LOHN, GEHALT, RENTE?20SVWZ+Gehalt November"))
        self.assertNotIn("EREF+", remittance)

    def test_lines_are_at_most_65_characters(self) -> None:
        self.assertTrue(all(len(line) <= 65 for line in self.lines), max(self.lines, key=len))

    def test_no_continuation_line_starts_with_colon_or_dash(self) -> None:
        for line in self.lines[1:-1]:
            if not re.match(r":\w+:", line):
                self.assertFalse(line.startswith((":", "-")), line)

    def test_wrapped_line_never_starts_with_dash(self) -> None:
        # ":86:116?00SEPA-UEBERWEISUNG?20EREF+RE-4711?21SVWZ+" is 50 characters,
        # so purpose[15] would be the first character of the second line.
        booking = Booking(**{**DEBIT.__dict__, "purpose": "A" * 15 + "-:-B"})
        lines = mt940.render(statement(booking)).decode(mt940.ENCODING).split("\r\n")
        remittance = next(index for index, line in enumerate(lines) if line.startswith(":86:"))
        self.assertEqual(len(lines[remittance]), 64)
        self.assertEqual(lines[remittance + 1][:4], "A-:-")

    def test_uses_swift_character_set_in_iso_8859_1(self) -> None:
        booking = Booking(**{**DEBIT.__dict__, "purpose": "Euro € {Test}? Łódź"})
        text = mt940.render(statement(booking)).decode(mt940.ENCODING)
        self.assertIn("SVWZ+Euro . .Test.. .ódz", text.replace("\r\n", ""))

    def test_rejects_amount_with_three_decimals(self) -> None:
        with self.assertRaises(ValueError):
            mt940.render(statement(Booking(**{**DEBIT.__dict__, "amount": Decimal("1.234")})))

    def test_empty_statement_still_has_balances(self) -> None:
        tags = [tag for tag, _ in re.findall(r":(\w+):([^\r]*)", mt940.render(statement()).decode(mt940.ENCODING))]
        self.assertEqual(tags, ["20", "25", "28C", "60F", "62F"])


class Camt052Test(SchemaAssertions):
    NS = {"c": camt052.NAMESPACE}

    def text(self, element: ET.Element, path: str) -> str | None:
        return element.findtext(path, namespaces=self.NS)

    def setUp(self) -> None:
        self.data = camt052.render(statement(DEBIT, CREDIT, FEE, PENDING))
        self.root = ET.fromstring(self.data)

    def test_validates_against_schema(self) -> None:
        self.assert_schema_valid(self.data, "camt.052.001.08.xsd")

    def test_is_utf8_with_declaration(self) -> None:
        self.assertTrue(self.data.startswith(b"<?xml version='1.0' encoding='UTF-8'?>"))
        self.assertIn("Müller".encode(), self.data)

    def test_header_and_report_identification(self) -> None:
        self.assertEqual(self.text(self.root, "c:BkToCstmrAcctRpt/c:GrpHdr/c:CreDtTm"), "2026-12-04T10:30:00+01:00")
        report = self.root.find("c:BkToCstmrAcctRpt/c:Rpt", self.NS)
        self.assertEqual(report.findtext("c:ElctrncSeqNb", namespaces=self.NS), "7")
        self.assertEqual(report.findtext("c:FrToDt/c:FrDtTm", namespaces=self.NS), "2026-11-30T00:00:00+01:00")
        self.assertEqual(report.findtext("c:Acct/c:Svcr/c:FinInstnId/c:BICFI", namespaces=self.NS), "DEMODEFFXXX")

    def test_times_use_the_bank_offset_including_summer_time(self) -> None:
        summer = Statement(
            **{
                **statement().__dict__,
                "created": dt.datetime(2026, 7, 1, 8, 0, tzinfo=dt.UTC),
                "from_date": dt.date(2026, 7, 1),
                "to_date": dt.date(2026, 7, 1),
            }
        )
        report = ET.fromstring(camt052.render(summer)).find("c:BkToCstmrAcctRpt/c:Rpt", self.NS)
        self.assertEqual(self.text(report, "c:CreDtTm"), "2026-07-01T10:00:00+02:00")
        self.assertEqual(self.text(report, "c:FrToDt/c:FrDtTm"), "2026-07-01T00:00:00+02:00")
        self.assertEqual(self.text(report, "c:FrToDt/c:ToDtTm"), "2026-07-01T23:59:59+02:00")

    def test_balances(self) -> None:
        balances = [
            (self.text(b, "c:Tp/c:CdOrPrtry/c:Cd"), self.text(b, "c:Amt"), self.text(b, "c:CdtDbtInd"))
            for b in self.root.iterfind(".//c:Bal", self.NS)
        ]
        self.assertEqual(balances, [("OPBD", "100.00", "CRDT"), ("CLBD", "1239.40", "DBIT")])

    def test_entry_status_book_and_pending(self) -> None:
        statuses = [self.text(entry, "c:Sts/c:Cd") for entry in self.root.iterfind(".//c:Ntry", self.NS)]
        self.assertEqual(statuses, ["BOOK", "BOOK", "BOOK", "PDNG"])

    def test_debit_entry_details(self) -> None:
        entry = self.root.find(".//c:Ntry", self.NS)
        details = entry.find("c:NtryDtls/c:TxDtls", self.NS)
        self.assertEqual(entry.findtext("c:Amt", namespaces=self.NS), "1234.50")
        self.assertEqual(entry.findtext("c:AcctSvcrRef", namespaces=self.NS), "E-2026-0001")
        self.assertEqual(details.findtext("c:Refs/c:EndToEndId", namespaces=self.NS), "RE-4711")
        self.assertEqual(details.findtext("c:RltdPties/c:Dbtr/c:Pty/c:Nm", namespaces=self.NS), "Erika Mustermann")
        self.assertEqual(details.findtext("c:RltdPties/c:Cdtr/c:Pty/c:Nm", namespaces=self.NS), "Max Müller & Söhne")
        self.assertEqual(details.findtext("c:RltdPties/c:CdtrAcct/c:Id/c:IBAN", namespaces=self.NS), CREDITOR.iban)
        self.assertEqual(self.text(details, "c:RltdAgts/c:CdtrAgt/c:FinInstnId/c:BICFI"), "DEMODEM1001")
        self.assertEqual(details.findtext("c:RmtInf/c:Ustrd", namespaces=self.NS), DEBIT.purpose)

    def test_bank_transaction_code_from_gvc(self) -> None:
        domain_paths = ("c:Domn/c:Cd", "c:Domn/c:Fmly/c:Cd", "c:Domn/c:Fmly/c:SubFmlyCd")
        codes = [
            (
                "/".join(self.text(code, path) or "" for path in domain_paths),
                self.text(code, "c:Prtry/c:Cd"),
                self.text(code, "c:Prtry/c:Issr"),
            )
            for code in self.root.iterfind(".//c:Ntry/c:BkTxCd", self.NS)
        ]
        self.assertEqual(
            codes,
            [
                ("PMNT/ICDT/ESCT", "NTRF+116", "DK"),
                ("PMNT/RCDT/SALA", "NTRF+153", "DK"),
                ("ACMT/OPCL/ACCC", "NCHG+805", "DK"),
                ("PMNT/ICDT/ESCT", "NTRF+116", "DK"),
            ],
        )

    def test_entry_without_counterparty_has_no_related_parties(self) -> None:
        fee = list(self.root.iterfind(".//c:Ntry", self.NS))[2]
        self.assertIsNone(fee.find(".//c:RltdPties", self.NS))

    def test_empty_report_validates(self) -> None:
        self.assert_schema_valid(camt052.render(statement()), "camt.052.001.08.xsd")


VOP_RESULTS = [
    VopResult("E2E-1", "DE88999543210001000011", "Max Mueller", "RCVC"),
    VopResult("E2E-2", "DE61999543210001000012", "Erika Musterfrau", "RVMC", matched_name="Erika Mustermann"),
    VopResult("E2E-3", "DE70999123450532013000", "Hans Wurst", "RVNM"),
    VopResult(
        "E2E-4", "AT611904300234573201", "Kunde AG", "RVNA", reason="Empfängerbank nimmt nicht am Verfahren teil"
    ),
    VopResult("E2E-5", "DE70999123450532013000", "Zeit Aus", "RVNA", reason="AB11"),
]


class Pain002Test(SchemaAssertions):
    NS = {"p": pain002.NAMESPACE}

    def render(self, results: list[VopResult]) -> bytes:
        return pain002.render_vop(
            results,
            message_id="VOP-0001",
            original_message_id="MSG-4711",
            created=dt.datetime(2026, 12, 4, 10, 30, tzinfo=BERLIN),
            original_payment_info_id="PMT-4711",
            debtor_agent_bic="DEMODEFFXXX",
        )

    def test_validates_against_schema(self) -> None:
        self.assert_schema_valid(self.render(VOP_RESULTS), "pain.002.001.10.xsd")

    def test_minimal_call_validates_against_schema(self) -> None:
        data = pain002.render_vop(
            VOP_RESULTS[:1], message_id="VOP-2", original_message_id="MSG-1", created=dt.datetime(2026, 12, 4, 10, 30)
        )
        self.assert_schema_valid(data, "pain.002.001.10.xsd")

    def test_group_information(self) -> None:
        root = ET.fromstring(self.render(VOP_RESULTS))
        group = root.find("p:CstmrPmtStsRpt/p:OrgnlGrpInfAndSts", self.NS)
        self.assertEqual(group.findtext("p:OrgnlMsgNmId", namespaces=self.NS), "pain.001.001.09")
        self.assertEqual(group.findtext("p:OrgnlNbOfTxs", namespaces=self.NS), "5")
        self.assertEqual(group.findtext("p:GrpSts", namespaces=self.NS), "RVCM")
        counts = {
            per.findtext("p:DtldSts", namespaces=self.NS): per.findtext("p:DtldNbOfTxs", namespaces=self.NS)
            for per in group.iterfind("p:NbOfTxsPerSts", self.NS)
        }
        self.assertEqual(counts, {"RCVC": "1", "RVMC": "1", "RVNM": "1", "RVNA": "2"})
        texts = [text.text for text in group.iterfind("p:StsRsnInf/p:AddtlInf", self.NS)]
        self.assertEqual({text.split(" ")[0] for text in texts}, {"RVMC", "RVNM", "RVNA"})
        self.assertTrue(all(len(text) <= 105 for text in texts))

    def test_transactions_except_matches_are_listed(self) -> None:
        root = ET.fromstring(self.render(VOP_RESULTS))
        payment = root.find("p:CstmrPmtStsRpt/p:OrgnlPmtInfAndSts", self.NS)
        self.assertEqual(payment.findtext("p:OrgnlPmtInfId", namespaces=self.NS), "PMT-4711")
        transactions = {
            tx.findtext("p:OrgnlEndToEndId", namespaces=self.NS): tx
            for tx in payment.iterfind("p:TxInfAndSts", self.NS)
        }
        self.assertEqual(list(transactions), ["E2E-2", "E2E-3", "E2E-4", "E2E-5"])
        close = transactions["E2E-2"]
        self.assertEqual(close.findtext("p:TxSts", namespaces=self.NS), "RVMC")
        self.assertEqual(close.findtext("p:StsRsnInf/p:AddtlInf", namespaces=self.NS), "Erika Mustermann")
        self.assertEqual(close.findtext("p:OrgnlTxRef/p:Cdtr/p:Pty/p:Nm", namespaces=self.NS), "Erika Musterfrau")
        iban_path = "p:OrgnlTxRef/p:CdtrAcct/p:Id/p:IBAN"
        self.assertEqual(close.findtext(iban_path, namespaces=self.NS), VOP_RESULTS[1].creditor_iban)
        self.assertIsNone(transactions["E2E-3"].find("p:StsRsnInf", self.NS))
        self.assertEqual(transactions["E2E-4"].findtext("p:StsRsnInf/p:Rsn/p:Cd", namespaces=self.NS), "AG03")
        self.assertIn("nimmt nicht", transactions["E2E-4"].findtext("p:StsRsnInf/p:AddtlInf", namespaces=self.NS))
        self.assertEqual(transactions["E2E-5"].findtext("p:StsRsnInf/p:Rsn/p:Cd", namespaces=self.NS), "AB11")
        self.assertIsNone(transactions["E2E-5"].find("p:StsRsnInf/p:AddtlInf", self.NS))

    def test_all_matched_gives_group_status_rcvc_without_transactions(self) -> None:
        root = ET.fromstring(self.render(VOP_RESULTS[:1]))
        self.assertEqual(root.findtext(".//p:GrpSts", namespaces=self.NS), "RCVC")
        self.assertIsNone(root.find(".//p:TxInfAndSts", self.NS))
        self.assertIsNone(root.find(".//p:OrgnlGrpInfAndSts/p:StsRsnInf", self.NS))

    def test_pending_omits_group_status(self) -> None:
        data = self.render([*VOP_RESULTS[:2], VopResult("E2E-9", "DE88999543210001000011", "Offen", "PDNG")])
        root = ET.fromstring(data)
        self.assertIsNone(root.find(".//p:GrpSts", self.NS))
        self.assertIsNone(root.find(".//p:PmtInfSts", self.NS))
        self.assert_schema_valid(data, "pain.002.001.10.xsd")

    def test_long_close_match_name_continues_in_second_line(self) -> None:
        name = "N" * 150
        result = VopResult("E2E-1", "DE88999543210001000011", "X", "RVMC", matched_name=name)
        root = ET.fromstring(self.render([result]))
        parts = [element.text for element in root.iterfind(".//p:TxInfAndSts/p:StsRsnInf/p:AddtlInf", self.NS)]
        self.assertEqual(parts, ["N" * 105, "N" * 45])

    def test_rejects_invalid_results(self) -> None:
        unknown_code = VopResult("E", "DE88999543210001000011", "X", "XXXX")
        close_match_without_name = VopResult("E", "DE88999543210001000011", "X", "RVMC")
        for results in ([], [unknown_code], [close_match_without_name]):
            with self.subTest(results=results), self.assertRaises(ValueError):
                self.render(results)


PAIN001 = """<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:pain.001.001.09">
  <CstmrCdtTrfInitn>
    <GrpHdr>
      <MsgId>MSG-4711</MsgId>
      <CreDtTm>2026-12-04T09:30:47.000Z</CreDtTm>
      <NbOfTxs>2</NbOfTxs>
      <CtrlSum>6655.86</CtrlSum>
      <InitgPty><Nm>Erika Mustermann</Nm></InitgPty>
    </GrpHdr>
    <PmtInf>
      <PmtInfId>PMT-4711</PmtInfId>
      <PmtMtd>TRF</PmtMtd>
      <BtchBookg>true</BtchBookg>
      <NbOfTxs>2</NbOfTxs>
      <CtrlSum>6655.86</CtrlSum>
      <PmtTpInf><SvcLvl><Cd>SEPA</Cd></SvcLvl>{local_instrument}</PmtTpInf>
      <ReqdExctnDt><Dt>2026-12-24</Dt></ReqdExctnDt>
      <Dbtr><Nm>Erika Mustermann</Nm></Dbtr>
      <DbtrAcct><Id><IBAN>DE70999123450532013000</IBAN></Id></DbtrAcct>
      <DbtrAgt><FinInstnId><BICFI>DEMODEFFXXX</BICFI></FinInstnId></DbtrAgt>
      <ChrgBr>SLEV</ChrgBr>
      <CdtTrfTxInf>
        <PmtId><EndToEndId>E2E-1</EndToEndId></PmtId>
        <Amt><InstdAmt Ccy="EUR">6543.14</InstdAmt></Amt>
        <CdtrAgt><FinInstnId><BICFI>DEMODEM1001</BICFI></FinInstnId></CdtrAgt>
        <Cdtr><Nm>Max Müller</Nm></Cdtr>
        <CdtrAcct><Id><IBAN>DE88999543210001000011</IBAN></Id></CdtrAcct>
        <RmtInf><Ustrd>Rechnung 4711</Ustrd></RmtInf>
      </CdtTrfTxInf>
      <CdtTrfTxInf>
        <PmtId><EndToEndId>NOTPROVIDED</EndToEndId></PmtId>
        <Amt><InstdAmt Ccy="EUR">112.72</InstdAmt></Amt>
        <Cdtr><Nm>Arbeitgeber GmbH</Nm></Cdtr>
        <CdtrAcct><Id><IBAN>DE61999543210001000012</IBAN></Id></CdtrAcct>
      </CdtTrfTxInf>
    </PmtInf>
  </CstmrCdtTrfInitn>
</Document>
"""


INSTANT = "<LclInstrm><Cd>INST</Cd></LclInstrm>"


def pain001_document(*replacements: tuple[str, str], local_instrument: str = "") -> bytes:
    text = PAIN001.replace("{local_instrument}", local_instrument)
    for old, new in replacements:
        assert old in text, old
        text = text.replace(old, new)
    return text.encode("utf-8")


class Pain001Test(SchemaAssertions):
    def test_fixture_validates_against_schema(self) -> None:
        self.assert_schema_valid(pain001_document(), "pain.001.001.09_GBIC_5.xsd")
        self.assert_schema_valid(pain001_document(local_instrument=INSTANT), "pain.001.001.09_GBIC_5.xsd")

    def test_reads_valid_document(self) -> None:
        order = pain001.read(pain001_document())
        self.assertIsInstance(order, CreditTransferOrder)
        self.assertEqual(order.message_id, "MSG-4711")
        self.assertEqual(order.debtor, Party("Erika Mustermann", "DE70999123450532013000", "DEMODEFFXXX"))
        self.assertFalse(order.instant)
        self.assertEqual(order.requested_execution_date, dt.date(2026, 12, 24))
        self.assertTrue(order.batch_booking)
        self.assertEqual(order.total, Decimal("6655.86"))
        first, second = order.transfers
        self.assertEqual(first.end_to_end_id, "E2E-1")
        self.assertEqual(first.amount, Decimal("6543.14"))
        self.assertEqual(first.currency, "EUR")
        self.assertEqual(first.creditor, Party("Max Müller", "DE88999543210001000011", "DEMODEM1001"))
        self.assertEqual(first.purpose, "Rechnung 4711")
        self.assertEqual(second.creditor.bic, None)
        self.assertEqual(second.purpose, "")

    def test_reads_instant_marker(self) -> None:
        order = pain001.read(pain001_document(local_instrument=INSTANT))
        self.assertTrue(order.instant)

    def test_reads_instant_marker_on_transaction_level(self) -> None:
        tx_type = "<PmtTpInf><SvcLvl><Cd>SEPA</Cd></SvcLvl><LclInstrm><Cd>INST</Cd></LclInstrm></PmtTpInf>"
        data = pain001_document(
            ("<PmtTpInf><SvcLvl><Cd>SEPA</Cd></SvcLvl></PmtTpInf>", ""),
            ("<EndToEndId>E2E-1</EndToEndId></PmtId>", "<EndToEndId>E2E-1</EndToEndId></PmtId>" + tx_type),
            ("<EndToEndId>NOTPROVIDED</EndToEndId></PmtId>", "<EndToEndId>NOTPROVIDED</EndToEndId></PmtId>" + tx_type),
        )
        self.assert_schema_valid(data, "pain.001.001.09_GBIC_5.xsd")
        self.assertTrue(pain001.read(data).instant)

    def test_reads_structured_reference_and_debtor_agent_not_provided(self) -> None:
        structured = (
            "<RmtInf><Strd><CdtrRefInf><Tp><CdOrPrtry><Cd>SCOR</Cd></CdOrPrtry></Tp>"
            "<Ref>RF18539007547034</Ref></CdtrRefInf></Strd></RmtInf>"
        )
        data = pain001_document(
            ("<RmtInf><Ustrd>Rechnung 4711</Ustrd></RmtInf>", structured),
            ("<BICFI>DEMODEFFXXX</BICFI>", "<Othr><Id>NOTPROVIDED</Id></Othr>"),
        )
        self.assert_schema_valid(data, "pain.001.001.09_GBIC_5.xsd")
        order = pain001.read(data)
        self.assertIsNone(order.debtor.bic)
        self.assertEqual(order.transfers[0].purpose, "RF18539007547034")

    def test_unscheduled_date_and_missing_batch_booking(self) -> None:
        data = pain001_document(("<Dt>2026-12-24</Dt>", "<Dt>1999-01-01</Dt>"), ("<BtchBookg>true</BtchBookg>", ""))
        order = pain001.read(data)
        self.assertIsNone(order.requested_execution_date)
        self.assertIsNone(order.batch_booking)

    def assert_rejected(self, data: bytes, *fragments: str) -> None:
        with self.assertRaises(DocumentError) as raised:
            pain001.read(data)
        for fragment in fragments:
            self.assertIn(fragment, raised.exception.detail)

    def test_rejects_doctype(self) -> None:
        data = pain001_document(("<Document xmlns=", "<!DOCTYPE Document><Document xmlns="))
        self.assert_rejected(data, "document type declarations")

    def test_rejects_entity(self) -> None:
        self.assert_rejected(b'<?xml version="1.0"?><!ENTITY x "y"><Document/>', "entities")

    def test_rejects_oversized_document(self) -> None:
        self.assert_rejected(b" " * (pain001.MAX_DOCUMENT_SIZE + 1), "exceed the limit")

    def test_rejects_wrong_namespace(self) -> None:
        data = pain001_document(("pain.001.001.09", "pain.001.001.03"))
        self.assert_rejected(data, "namespace", "pain.001.001.09")

    def test_rejects_malformed_xml(self) -> None:
        self.assert_rejected(pain001_document(("</Document>", "")), "not well-formed")

    def test_rejects_number_of_transactions_mismatch(self) -> None:
        data = pain001_document(("</BtchBookg>\n      <NbOfTxs>2<", "</BtchBookg>\n      <NbOfTxs>3<"))
        path = "/Document/CstmrCdtTrfInitn/PmtInf/NbOfTxs"
        self.assert_rejected(data, path, "declares 3 transactions, found 2", "A3 2.2.1.5")

    def test_rejects_group_control_sum_mismatch(self) -> None:
        data = pain001_document(("6655.86</CtrlSum>\n      <InitgPty>", "6655.87</CtrlSum><InitgPty>"))
        self.assert_rejected(data, "/Document/CstmrCdtTrfInitn/GrpHdr/CtrlSum", "6655.87", "A3 2.2.1.3")

    def test_rejects_bad_iban(self) -> None:
        data = pain001_document(("DE88999543210001000011", "DE89999543210001000011"))
        self.assert_rejected(data, "/PmtInf/CdtTrfTxInf[1]/CdtrAcct/Id/IBAN", "not a valid IBAN")

    def test_rejects_three_decimals(self) -> None:
        data = pain001_document(("6543.14", "6543.141"), ("<CtrlSum>6655.86</CtrlSum>", "<CtrlSum>6655.861</CtrlSum>"))
        self.assert_rejected(data, "CtrlSum", "more than 2 decimal places")

    def test_rejects_three_decimals_in_amount(self) -> None:
        data = pain001_document(('<InstdAmt Ccy="EUR">112.72</InstdAmt>', '<InstdAmt Ccy="EUR">112.725</InstdAmt>'))
        self.assert_rejected(data, "/CdtTrfTxInf[2]/Amt/InstdAmt", "more than 2 decimal places")

    def test_rejects_non_euro(self) -> None:
        data = pain001_document(('Ccy="EUR">112.72', 'Ccy="USD">112.72'))
        self.assert_rejected(data, "/CdtTrfTxInf[2]/Amt/InstdAmt/@Ccy", "EUR")

    def test_rejects_zero_amount(self) -> None:
        data = pain001_document(('Ccy="EUR">112.72', 'Ccy="EUR">0.00'), ("6655.86", "6543.14"))
        self.assert_rejected(data, "InstdAmt", "outside")

    def test_rejects_missing_creditor_name(self) -> None:
        data = pain001_document(("<Cdtr><Nm>Arbeitgeber GmbH</Nm></Cdtr>", "<Cdtr></Cdtr>"))
        self.assert_rejected(data, "/CdtTrfTxInf[2]/Cdtr/Nm", "mandatory element missing")

    def test_rejects_blank_creditor_name(self) -> None:
        data = pain001_document(("<Nm>Arbeitgeber GmbH</Nm>", "<Nm>   </Nm>"))
        self.assert_rejected(data, "/CdtTrfTxInf[2]/Cdtr/Nm", "blanks")

    def test_rejects_two_payment_information_blocks(self) -> None:
        text = pain001_document().decode()
        block = text[text.index("<PmtInf>") : text.index("</PmtInf>") + len("</PmtInf>")]
        data = text.replace(block, block + block).encode()
        self.assert_rejected(data, "2 payment information blocks", "[Messages] C.10.2")

    def test_rejects_elements_out_of_order(self) -> None:
        swapped = "<BtchBookg>true</BtchBookg><PmtMtd>TRF</PmtMtd>"
        data = pain001_document(("<PmtMtd>TRF</PmtMtd>\n      <BtchBookg>true</BtchBookg>", swapped))
        self.assert_rejected(data, "/PmtInf/PmtMtd", "out of order")

    def test_rejects_unknown_local_instrument(self) -> None:
        data = pain001_document(local_instrument="<LclInstrm><Cd>CORE</Cd></LclInstrm>")
        self.assert_rejected(data, "LclInstrm/Cd", "INST")

    def test_rejects_date_time_for_sct(self) -> None:
        data = pain001_document(("<Dt>2026-12-24</Dt>", "<DtTm>2026-12-24T10:00:00</DtTm>"))
        self.assert_rejected(data, "ReqdExctnDt/DtTm", "not permitted for SCT")

    def test_rejects_identifier_with_double_slash(self) -> None:
        self.assert_rejected(pain001_document(("<EndToEndId>E2E-1<", "<EndToEndId>E2E//1<")), "EndToEndId", "'//'")


if __name__ == "__main__":
    unittest.main()
