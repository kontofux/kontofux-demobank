"""Catalogue of every rule the server enforces.

Each rejection the server sends names exactly one rule: a stable id, the
return code the specification prescribes for it, the spec section it comes
from, and a one-line summary. The detail of a concrete violation (what was
expected, what was found) is added by :class:`Finding`.

A test checks that every rule is used and that no response code is produced
without a rule.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class Rule:
    id: str
    code: str
    ref: str
    summary: str


class Severity(Enum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True)
class Finding:
    """One concrete violation of a rule, located in a message."""

    rule: Rule
    detail: str
    location: str = ""
    segment_number: int | None = None  # customer segment it refers to (HIRMS), None = message
    element: str = ""  # Bezugsdatenelement, e.g. "3" or "3,2" ([Formals] data dictionary)
    severity: Severity = Severity.ERROR
    params: tuple[str, ...] = ()

    def describe(self) -> str:
        where = f" {self.location}:" if self.location else ""
        return f"{self.severity.value.upper()} {self.rule.id}{where} {self.detail} [{self.rule.ref}]"


def _r(id: str, code: str, ref: str, summary: str) -> Rule:
    rule = Rule(id, code, ref, summary)
    ALL[id] = rule
    return rule


ALL: dict[str, Rule] = {}

# --- Transport ([Formals] data dictionary "Kommunikationsdienst", "Filterfunktion") ---
HTTP_NOT_BASE64 = _r(
    "HTTP-01", "9110", "Formals D.3, data dictionary 'Filterfunktion'; convention (design §8)",
    "the HTTP body is neither Base64 nor a FinTS message",
)
HTTP_UNFILTERED = _r(
    "HTTP-02", "0010", "convention (design §8)",
    "the HTTP body is a FinTS message without Base64 encoding (accepted, answered in Base64)",
)

# --- Syntax ([Formals] H.1) ---
SYN_UNTERMINATED = _r("SYN-01", "9110", "Formals H.1.2", "segment not terminated by the segment end character")
SYN_RELEASE_AT_END = _r("SYN-02", "9110", "Formals H.1.3", "release character at the end of the data")
SYN_BINARY_HEADER = _r("SYN-03", "9110", "Formals H.1.4", "binary data not introduced by '@<length>@'")
SYN_BINARY_LENGTH = _r("SYN-04", "9110", "Formals H.1.4", "binary length does not match the data")
SYN_UNESCAPED_AT = _r("SYN-05", "9110", "Formals H.1.3", "unescaped syntax character '@' in data")
SYN_EMPTY = _r("SYN-06", "9110", "Formals H.1.2, B.6.1", "empty message")

SYNTAX_RULES = {
    "unterminated": SYN_UNTERMINATED,
    "release-at-end": SYN_RELEASE_AT_END,
    "binary-header": SYN_BINARY_HEADER,
    "binary-length": SYN_BINARY_LENGTH,
    "unescaped-binary-marker": SYN_UNESCAPED_AT,
}

# --- Message structure ([Formals] B.5, B.6, B.8) ---
MSG_NO_HEADER = _r("MSG-01", "9110", "Formals B.5.2, B.6.1", "the first segment is not the message header HNHBK:3")
MSG_NO_TRAILER = _r("MSG-02", "9110", "Formals B.5.3, B.6.1", "the last segment is not the message trailer HNHBS:1")
MSG_SIZE = _r("MSG-03", "9110", "Formals B.5.2, B.7.6", "message size in HNHBK differs from the actual size")
MSG_VERSION = _r("MSG-04", "9185", "Formals B.5.2, B.7.6", "HBCI version in HNHBK is not 300 (FinTS 3.0)")
MSG_TRAILER_NUMBER = _r("MSG-05", "9110", "Formals B.5.3", "message number in HNHBS differs from HNHBK")
MSG_SEGMENT_NUMBERS = _r(
    "MSG-06", "9110", "Formals data dictionary 'Segmentnummer'; PINTAN B.9.8/B.9.10",
    "segment numbers are not consecutive from 1 (HNVSK 998, HNVSD 999)",
)
MSG_ENVELOPE = _r(
    "MSG-07", "9110", "Formals B.8; PINTAN B.9.8-B.9.10",
    "HNVSK must be followed by HNVSD holding all other segments except HNHBK/HNHBS",
)
MSG_NOT_ENCRYPTED = _r(
    "MSG-08", "9110", "Formals B.8, C.5; PINTAN B.9.8",
    "a non-anonymous message must use the encryption envelope HNVSK/HNVSD",
)
MSG_SEGMENT_UNKNOWN = _r(
    "MSG-09", "9110", "Formals D.6, B.7.4 (design §8)",
    "unknown segment or segment version not offered in the BPD",
)
MSG_SEGMENT_OUTDATED = _r(
    "MSG-10", "9180", "Formals D.6, B.7.4 (design §8)",
    "segment version older than any version this bank offers",
)
MSG_BEZUGSSEGMENT = _r(
    "MSG-11", "9150", "Formals data dictionary 'Segmentkopf'", "customer segments must not carry a reference segment",
)
MSG_TOO_LARGE = _r("MSG-12", "9110", "Formals D.2 'Maximale Nachrichtengröße'", "message exceeds the maximum size")

# --- Data elements ([Formals] B.3, B.4) ---
DE_MISSING = _r("DE-01", "9160", "Formals B.3.1", "mandatory data element missing")
DE_NOT_ALLOWED = _r("DE-02", "9150", "Formals B.3.1", "data element present where it must not be")
DE_TOO_LONG = _r("DE-03", "9140", "Formals B.3.3", "data element too long")
DE_TOO_SHORT = _r("DE-04", "9145", "Formals B.3.3", "data element too short")
DE_FORMAT = _r("DE-05", "9130", "Formals B.4", "data element violates its format")
DE_VALUE = _r("DE-06", "9210", "Formals B.3.2", "value not among the allowed values")
DE_TOO_MANY = _r("DE-07", "9170", "Formals B.3.1, H.1.5", "data element occurs too often")
DE_BINARY = _r("DE-08", "9130", "Formals B.4.1, H.1.4", "binary data where text is expected or vice versa")
DE_EXTRA = _r("DE-09", "9110", "Formals H.1.2", "more data elements than the segment version defines")
DE_TRIMMED = _r(
    "DE-10", "9130", "Formals B.4.1", "leading or trailing blanks must be removed before sending",
)

# --- Dialog ([Formals] C) ---
DLG_UNKNOWN = _r(
    "DLG-01", "9800", "Formals C.1.2, B.7.6 (design §8: no dedicated code)",
    "dialog ID unknown, ended or expired",
)
DLG_MSG_NUMBER = _r("DLG-02", "9800", "Formals C.1.2, data dictionary 'Nachrichtennummer'", "unexpected message number")
DLG_FIRST_MSG = _r("DLG-03", "9120", "Formals C.3.1", "dialog ID 0 requires a dialog initialisation (HKIDN, HKVVB)")
DLG_INIT_TWICE = _r("DLG-04", "9120", "Formals C.3", "dialog initialisation inside an open dialog")
DLG_BANK = _r("DLG-05", "9210", "Formals C.3.1; Codes B.4", "Kreditinstitutskennung does not name this bank")
DLG_SYSTEM_ID = _r(
    "DLG-06", "9391", "Formals C.8; PINTAN B.9.3", "customer system ID unknown; synchronise (HKSYN) first",
)
DLG_SYNC_MODE = _r("DLG-07", "9210", "Formals C.8; PINTAN B.7", "only synchronisation mode 0 (new system ID) is offered")
DLG_ANON_ORDER = _r("DLG-08", "9380", "Formals C.5", "business transaction not allowed in an anonymous dialog")
DLG_END_ID = _r("DLG-09", "9210", "Formals C.4.2", "Dialog-ID in HKEND differs from the message header")
DLG_TIMEOUT = _r(
    "DLG-10", "9800", "Formals C.6, D.2 'Maximaler Timeout-Wert' (design §8: no dedicated code)",
    "dialog expired after inactivity",
)
DLG_ANON_SYNC = _r("DLG-11", "9210", "Formals C.5, C.8", "an anonymous dialog cannot synchronise")
DLG_LANGUAGE = _r("DLG-12", "9210", "Formals C.3.1; Codes B.4", "dialog language not supported")

# --- Security ([HBCI] B.5, [PINTAN] B.9) ---
SEC_PROFILE = _r("SEC-01", "9340", "PINTAN B.9.1", "security profile must be PIN:1 or PIN:2")
SEC_MISSING = _r("SEC-02", "9160", "Formals B.6.1; PINTAN B.7", "signature (HNSHK/HNSHA) missing")
SEC_CONTROL_REF = _r(
    "SEC-03", "9340", "HBCI data dictionary 'Sicherheitskontrollreferenz'",
    "Sicherheitskontrollreferenz differs between HNSHK and HNSHA",
)
SEC_FUNCTION = _r(
    "SEC-04", "9340", "PINTAN B.9.4, B.8.2",
    "Sicherheitsfunktion must be 999 (one-step) or a two-step method from HITANS allowed for the user",
)
SEC_ENC_FUNCTION = _r("SEC-05", "9340", "PINTAN B.9.8", "HNVSK Sicherheitsfunktion must be 998 (plain text)")
SEC_PIN_WRONG = _r("SEC-06", "9942", "PINTAN B.6; Codes B.4", "PIN invalid (or user unknown)")
SEC_PIN_LOCKING = _r("SEC-07", "9931", "PINTAN C.2.1; Codes B.4", "PIN locked after too many wrong attempts")
SEC_PIN_LOCKED = _r("SEC-08", "9930", "PINTAN C.2; Codes B.4", "PIN is locked")
SEC_TAN_IN_SIGNATURE = _r(
    "SEC-09", "3910", "PINTAN B.9.7",
    "a TAN in HNSHA is not allowed in process variant 2; it was ignored",
)
SEC_USER_MISMATCH = _r(
    "SEC-10", "9340", "PINTAN B.9.2-B.9.3", "Benutzerkennung in HNSHK/HNVSK does not match the dialog's user",
)
SEC_METHOD_NOT_ALLOWED = _r(
    "SEC-11", "3920", "PINTAN B.6.1 (Rückmeldungscode 3920)",
    "the chosen TAN method is not allowed for the user; dialog ended (9800 + 3920)",
)
SEC_PRODUCT = _r("SEC-12", "9078", "Codes B.4 (9078, 3078, 3079)", "FinTS product not registered with this bank")
SEC_STRONG_AUTH = _r(
    "SEC-13", "9075", "PINTAN B.6.1 (3075/9075)", "strong customer authentication required (two-step dialog)",
)

# --- Strong customer authentication ([PINTAN] B.4, B.5) ---
SCA_TAN_WRONG = _r("SCA-01", "9941", "PINTAN B.6; Codes B.4", "TAN invalid")
SCA_TAN_USED = _r(
    "SCA-02", "9943", "Codes B.4 (design §8: [PINTAN] B.6 lists 9991)", "TAN already used for this order",
)
SCA_TIMEOUT = _r("SCA-03", "9951", "PINTAN B.4.4.2, B.6", "two-step process timed out; TAN invalid")
SCA_ORDER_UNKNOWN = _r("SCA-04", "9210", "PINTAN B.6.1 (9210)", "Auftragsreferenz unknown")
SCA_NO_HKTAN = _r(
    "SCA-05", "9210", "PINTAN B.4.2.1, B.6 (9210 'Zwei-Schritt-TAN inkonsistent')",
    "order needs strong customer authentication but the message has no HKTAN",
)
SCA_PROCESS = _r("SCA-06", "9210", "PINTAN B.5.1, B.5.2", "TAN-Prozess not allowed here")
SCA_SEGMENT_REF = _r(
    "SCA-07", "9210", "PINTAN B.5.1, B.5.2 ('Segmentkennung')",
    "HKTAN Segmentkennung does not name the order segment in the same message",
)
SCA_ONE_ORDER = _r("SCA-08", "9953", "PINTAN B.6", "only one order requiring a TAN per message")
SCA_DECOUPLED_REJECTED = _r("SCA-09", "9941", "PINTAN B.4.2.2", "the approval was rejected on the second device")
SCA_NOT_DECOUPLED = _r("SCA-10", "9210", "PINTAN B.5.2 (TAN-Prozess S)", "status query (S) only for decoupled methods")
SCA_NOT_PENDING = _r("SCA-11", "9120", "PINTAN B.6.1 (0030)", "a TAN or status query was expected for the pending order")
SCA_MEDIUM = _r("SCA-12", "9210", "PINTAN B.5 ('Bezeichnung des TAN-Mediums')", "TAN medium unknown for this user")
SCA_TAN_MISSING = _r("SCA-13", "9160", "PINTAN B.9.7", "TAN missing in HNSHA for TAN-Prozess 2")
SCA_ONE_STEP = _r(
    "SCA-14", "9955", "PINTAN B.8.2",
    "order needs a TAN but the dialog uses the one-step procedure 999; open a dialog with a two-step method",
)
SEC_MULTI_SIGNATURE = _r(
    "SEC-14", "9170", "PINTAN B.4.2.1.2 (out of scope, design §3)", "more than one signature (multi-signature) is not supported",
)
SEC_PIN_MISSING = _r("SEC-15", "9160", "PINTAN B.9.7", "PIN missing in HNSHA")

# --- Business transactions ([Messages], [VOP]) ---
BIZ_NOT_ALLOWED = _r("BIZ-01", "9380", "Formals E.3 (UPD 'Erlaubte Geschäftsvorfälle')", "not allowed for this account")
BIZ_ACCOUNT = _r("BIZ-02", "9210", "Messages B.3; Formals E.3", "account unknown for this user")
BIZ_TOUCHDOWN = _r(
    "BIZ-03", "9210", "Formals B.6.3", "Aufsetzpunkt unknown, from another dialog, or for another request",
)
BIZ_SEPA_DESCRIPTOR = _r(
    "BIZ-04", "9210", "Messages C.10.2.1; DFÜ-A3", "SEPA descriptor not offered in HISPAS",
)
BIZ_PAIN = _r("BIZ-05", "9210", "DFÜ-A3 (pain.001.001.09)", "pain.001 document invalid")
BIZ_DEBTOR = _r("BIZ-06", "9210", "Messages C.10.2.1", "ordering account in the pain.001 differs from the segment")
BIZ_DATE = _r("BIZ-07", "9210", "Messages C.10.2.2, C.10.2.3", "execution date not allowed")
BIZ_INSTANT_LIMIT = _r("BIZ-08", "9210", "Messages C.10.2.9; Codes B.4", "amount too large for an instant payment")
BIZ_ORDER_UNKNOWN = _r("BIZ-09", "9210", "Messages C.10.2.2.4, C.10.2.3.6", "order (Auftragsidentifikation) unknown")
BIZ_CAMT_DESCRIPTOR = _r(
    "BIZ-10", "9210", "Messages C.2.3.1.1.1", "none of the requested camt formats is offered",
)
BIZ_FUNDS = _r("BIZ-11", "9210", "Messages C.10.2.1", "insufficient funds (over the account limit)")
BIZ_PERIOD = _r("BIZ-12", "9210", "Messages C.2.1.1.1, C.2.3.1.1.1", "invalid period (from after to)")
BIZ_VOP_REQUIRED = _r(
    "BIZ-13", "9076", "VOP C.10.7 (migration phase)", "payment submitted without Verification of Payee",
)
BIZ_VOP_ID = _r("BIZ-14", "9010", "VOP C.10.7.1.2", "VOP-ID unknown or does not match")
BIZ_VOP_ORDER = _r("BIZ-15", "9010", "VOP C.10.7.1.2", "order differs from the one checked with HKVPP")
BIZ_VOP_FAILED = _r(
    "BIZ-16", "9250", "VOP C.10.7.1.1", "name check not possible; try again later or use opt-out",
)
BIZ_VOP_POLLING = _r("BIZ-17", "9210", "VOP C.10.7.1.1", "Polling-ID or Aufsetzpunkt unknown")

# --- Fault injection (scenarios) ---
FAULT_INJECTED = _r("FLT-01", "9010", "demobank.toml [[fault]]", "fault injected by the scenario configuration")
