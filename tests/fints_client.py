"""A deliberately simple FinTS test client for the end-to-end tests.

Messages are assembled from hand-written segment strings following the
spec's examples ([PINTAN] F.2), not from the server's schema tables, so a
mistake in a table is not mirrored by the tests. Responses are split with
the server's syntax layer, which has its own spec-derived tests.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal

from demobank.engine import Server
from demobank.syntax import RawSegment, parse
from demobank.trace import MessageTrace

SYNTAX = "?+:'@"
RULE_ID = re.compile(r"\([A-Z]{2,4}-\d{2}[,)]")


def esc(text: str) -> str:
    return "".join("?" + c if c in SYNTAX else c for c in text)


def binary(data: bytes) -> str:
    return f"@{len(data)}@" + data.decode("latin-1")


def text(atom_value: bytes) -> str:
    return atom_value.decode("latin-1")


@dataclass
class Response:
    raw: bytes
    segments: list[RawSegment]
    trace: MessageTrace

    @classmethod
    def of(cls, raw: bytes, trace: MessageTrace) -> Response:
        segments = []
        for segment in parse(raw):
            if segment.code == "HNVSD":
                segments.extend(parse(segment.elements[1][0].value))
            else:
                segments.append(segment)
        return cls(raw, segments, trace)

    def find(self, code: str) -> list[RawSegment]:
        return [s for s in self.segments if s.code == code]

    def one(self, code: str) -> RawSegment:
        found = self.find(code)
        assert len(found) == 1, f"expected one {code}, got {len(found)}: {self.raw!r}"
        return found[0]

    def returns(self) -> list[tuple[str, str, str, tuple[str, ...]]]:
        """(segment, code, text, params) of every Rückmeldung in HIRMG/HIRMS."""
        result = []
        for segment in self.segments:
            if segment.code in ("HIRMG", "HIRMS"):
                for element in segment.elements[1:]:
                    values = [text(a.value) for a in element]
                    result.append((segment.code, values[0], values[2] if len(values) > 2 else "", tuple(values[3:])))
        return result

    def codes(self) -> list[str]:
        return [code for _, code, _, _ in self.returns()]

    def params(self, code: str) -> tuple[str, ...]:
        return next(p for _, c, _, p in self.returns() if c == code)

    @property
    def dialog_id(self) -> str:
        return text(self.segments[0].elements[3][0].value)


def value(segment: RawSegment, element: int, group: int = 0) -> str:
    """Element numbering as in the spec tables (1 = Segmentkopf)."""
    atoms = segment.elements[element - 1] if element - 1 < len(segment.elements) else []
    return text(atoms[group].value) if group < len(atoms) else ""


def raw_value(segment: RawSegment, element: int, group: int = 0) -> bytes:
    atoms = segment.elements[element - 1]
    return atoms[group].value


@dataclass
class Client:
    server: Server
    bank: str = "demo"
    login: str = "alice"
    pin: str = "12345"
    blz: str = "99912345"
    function: str = "999"
    system_id: str = "0"
    product: str = "DemoTestClient"
    dialog_id: str = "0"
    number: int = 0
    anonymous: bool = False
    history: list[Response] = field(default_factory=list)

    def message(self, segments: list[str], tan: str | None = None, number: int | None = None) -> bytes:
        number = number if number is not None else self.number + 1
        if self.anonymous:
            body = [_numbered(s, i + 2) for i, s in enumerate(segments)]
            return _frame(self.dialog_id, number, "".join(body), len(body) + 2)
        version = "1" if self.function == "999" else "2"
        control = "4711"
        now = dt.datetime(2026, 12, 4, 12, 0, 0)
        stamp = f"1:{now:%Y%m%d}:{now:%H%M%S}"
        head = (
            f"HNSHK:2:4+PIN:{version}+{self.function}+{control}+1+1+1::{esc(self.system_id)}+1+{stamp}"
            f"+1:999:1+6:10:16+280:{self.blz}:{esc(self.login)}:S:0:0'"
        )
        body = [_numbered(s, i + 3) for i, s in enumerate(segments)]
        signature = f"+{esc(self.pin)}:{esc(tan)}" if tan else f"+{esc(self.pin)}"
        tail = f"HNSHA:{len(body) + 3}:2+{control}+{signature}'"
        inner = head + "".join(body) + tail
        envelope = (
            f"HNVSK:998:3+PIN:{version}+998+1+1::{esc(self.system_id)}+{stamp}+2:2:13:{binary(bytes(8))}:5:1"
            f"+280:{self.blz}:{esc(self.login)}:V:0:0+0'"
            f"HNVSD:999:1+{binary(inner.encode('latin-1'))}'"
        )
        return _frame(self.dialog_id, number, envelope, len(body) + 4)

    def send_raw(self, raw: bytes) -> Response:
        trace = MessageTrace(self.bank, "")
        outcome = self.server.handle(self.bank, raw, trace)
        assert outcome.body is not None
        response = Response.of(outcome.body, trace)
        for _, code, explanation, _ in response.returns():
            # every rejection names its rule (docs/design.md §5); 9050/9800 are summaries
            assert not code.startswith("9") or code in ("9050", "9800") or RULE_ID.search(explanation), (code, explanation)
        self.history.append(response)
        return response

    def send(self, *segments: str, tan: str | None = None) -> Response:
        response = self.send_raw(self.message(list(segments), tan))
        self.number += 1
        if self.dialog_id == "0":
            self.dialog_id = response.dialog_id
        return response

    def init(self, *extra: str, bpd: int = 0, upd: int = 0, tan_segment: bool | None = None, sync: bool = False) -> Response:
        customer = "9999999999" if self.anonymous else self.login
        status = "0" if self.anonymous else "1"
        segments = [
            f"HKIDN:2+280:{self.blz}+{esc(customer)}+{esc(self.system_id)}+{status}",
            f"HKVVB:3+{bpd}+{upd}+0+{esc(self.product)}+1.0",
        ]
        if tan_segment if tan_segment is not None else self.function != "999":
            segments.append("HKTAN:7+4+HKIDN")
        if sync:
            segments.append("HKSYN:3+0")
        self.dialog_id, self.number = "0", 0
        return self.send(*segments, *extra)

    def end(self) -> Response:
        response = self.send(f"HKEND:1+{esc(self.dialog_id)}")
        self.dialog_id, self.number = "0", 0
        return response

    def synchronise(self) -> str:
        """Fetches a customer system ID in a one-step dialog ([Formals] C.8)."""
        function, self.function = self.function, "999"
        response = self.init(sync=True)
        self.system_id = value(response.one("HISYN"), 2)
        self.end()
        self.function = function
        return self.system_id

    def login_with_tan(self, tan: str = "123456") -> Response:
        response = self.init()
        if "0030" in response.codes():
            reference = value(response.one("HITAN"), 4)
            response = self.send(f"HKTAN:7+2++++{reference}+N", tan=tan)
        return response


def _numbered(segment: str, number: int) -> str:
    code, _, rest = segment.partition(":")
    return f"{code}:{number}:{rest}'"


def _frame(dialog_id: str, number: int, middle: str, trailer_number: int) -> bytes:
    trailer = f"HNHBS:{trailer_number}:1+{number}'"
    head = f"HNHBK:1:3+{0:012d}+300+{esc(dialog_id)}+{number}'"
    size = len((head + middle + trailer).encode("latin-1"))
    head = f"HNHBK:1:3+{size:012d}+300+{esc(dialog_id)}+{number}'"
    return (head + middle + trailer).encode("latin-1")


def kti(iban: str, bic: str = "DEMODEFFXXX") -> str:
    return f"{iban}:{bic}"


def pain001(debtor_iban: str, creditor_name: str, creditor_iban: str, amount: Decimal | str, *, instant: bool = False, date: str = "1999-01-01", purpose: str = "Demo", message_id: str = "MSG-1", debtor_name: str = "Alice Demo") -> bytes:
    """A minimal pain.001.001.09 (one transaction) as DK Annex 3 describes it."""
    instrument = "<LclInstrm><Cd>INST</Cd></LclInstrm>" if instant else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:pain.001.001.09">
<CstmrCdtTrfInitn>
<GrpHdr><MsgId>{message_id}</MsgId><CreDtTm>2026-12-04T12:00:00</CreDtTm><NbOfTxs>1</NbOfTxs><CtrlSum>{amount}</CtrlSum><InitgPty><Nm>{debtor_name}</Nm></InitgPty></GrpHdr>
<PmtInf><PmtInfId>PMT-1</PmtInfId><PmtMtd>TRF</PmtMtd><NbOfTxs>1</NbOfTxs><CtrlSum>{amount}</CtrlSum>
<PmtTpInf><SvcLvl><Cd>SEPA</Cd></SvcLvl>{instrument}</PmtTpInf>
<ReqdExctnDt><Dt>{date}</Dt></ReqdExctnDt>
<Dbtr><Nm>{debtor_name}</Nm></Dbtr><DbtrAcct><Id><IBAN>{debtor_iban}</IBAN></Id></DbtrAcct>
<DbtrAgt><FinInstnId><BICFI>DEMODEFFXXX</BICFI></FinInstnId></DbtrAgt>
<ChrgBr>SLEV</ChrgBr>
<CdtTrfTxInf><PmtId><EndToEndId>E2E-1</EndToEndId></PmtId><Amt><InstdAmt Ccy="EUR">{amount}</InstdAmt></Amt>
<Cdtr><Nm>{creditor_name}</Nm></Cdtr><CdtrAcct><Id><IBAN>{creditor_iban}</IBAN></Id></CdtrAcct>
<RmtInf><Ustrd>{purpose}</Ustrd></RmtInf></CdtTrfTxInf>
</PmtInf>
</CstmrCdtTrfInitn>
</Document>""".encode()
