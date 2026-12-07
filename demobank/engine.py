"""The message pipeline of one demo bank (docs/design.md §2).

``unwrap -> dialog -> security -> faults -> segments -> SCA/VoP -> handlers
-> reply -> wrap``. Every rejection carries a :class:`~demobank.rules.Finding`
naming its rule; every step is written to the message trace.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from . import envelope, params, rules, vop
from .clock import Clock
from .config import BankConfig, FaultConfig, ServerConfig, TanMethod, UserConfig
from .dialog import Dialog, DialogStore
from .envelope import Abort, Incoming, Security, Unknown
from .handlers import TRANSACTIONS
from .handlers.base import Context, Order, Rejected
from .ledger import Ledger
from .responses import Code, DataSegment, Reply, from_finding, ok
from .rules import Finding, Severity
from .sca import NOCHALLENGE, NOREF, PendingOrder, procedure
from .schema import Registry
from .schema.core import Decoded
from .trace import MessageTrace, json_value, mask_ranges, printable, render_value

ANONYMOUS_CUSTOMER = "9999999999"  # [Formals] C.5
ADMIN_SEGMENTS = ("HKIDN", "HKVVB", "HKSYN", "HKEND", "HNSHK", "HNSHA")
INIT_CODES = ("HKIDN", "HKVVB", "HKSYN", "HKTAN")


@dataclass
class Outcome:
    """What the transport sends back."""

    body: bytes | None
    http_status: int = 200
    delay_ms: int = 0
    close_connection: bool = False


@dataclass
class Signature:
    user: UserConfig | None
    function: str
    profile_version: str
    system_id: str
    tan: str | None
    pin_ok: bool


@dataclass
class _State:
    """Per-message scratch state."""

    incoming: Incoming
    trace: MessageTrace
    reply: Reply = field(default_factory=Reply)
    signature: Signature | None = None
    pointer: str = ""
    fault: FaultConfig | None = None


class BankRuntime:
    def __init__(self, bank: BankConfig, server: ServerConfig, registry: Registry, clock: Clock) -> None:
        self.bank = bank
        self.registry = registry
        self.clock = clock
        self.url = f"https://{_url_host(server.host)}:{server.port}/fints/{bank.id}"
        self.max_bytes = server.max_message_bytes
        self.timeout_s = server.dialog_timeout_s
        self.ledger = Ledger(bank, clock.today())
        self.dialogs = DialogStore(f"{bank.id[:6].upper()}", server.dialog_timeout_s)
        self.offered = _offer(bank, registry)
        self.locked = {u.login for u in bank.users if u.locked}
        self.pin_failures: dict[str, int] = {}
        self.login_sca_done: set[tuple[str, str]] = set()
        self.issued_system_ids: set[str] = set()
        self.used_references: set[str] = set()
        self.vop_checks: dict[bytes, vop.VopCheck] = {}
        self.fault_hits: dict[int, int] = {}
        self._counter = 0

    def next_id(self, prefix: str) -> str:
        self._counter += 1
        return f"{prefix}{self._counter:07d}"

    # ------------------------------------------------------------------ entry

    def handle(self, raw: bytes, trace: MessageTrace) -> Outcome:
        now = self.clock.now()
        trace.time = now.isoformat(sep=" ")
        try:
            if len(raw) > self.max_bytes:
                raise Abort(Finding(rules.MSG_TOO_LARGE, f"{len(raw)} bytes; HIBPA allows {self.max_bytes // 1024} KB"))
            incoming = envelope.unwrap(raw, self.registry)
        except Abort as abort:
            return self._abort(raw, abort, trace, None)
        state = _State(incoming, trace)
        trace.number = incoming.number
        trace.dialog = incoming.dialog_id
        try:
            if incoming.dialog_id == "0":
                outcome = self._initialise(state, now)
            else:
                outcome = self._continue(state, now)
        except Abort as abort:
            return self._abort(raw, abort, trace, state)
        return outcome

    # --------------------------------------------------------- dialog start

    def _initialise(self, state: _State, now: dt.datetime) -> Outcome:
        incoming, reply = state.incoming, state.reply
        hkidn = _first(incoming, "HKIDN")
        hkvvb = _first(incoming, "HKVVB")
        if hkidn is None or hkvvb is None:
            raise Abort(Finding(rules.DLG_FIRST_MSG, "dialog ID 0 without HKIDN and HKVVB"), "0", incoming.number)
        dialog_id = self.dialogs.new_id()
        state.trace.dialog = dialog_id
        state.pointer = f"{dialog_id}#{incoming.number}"
        self._segment_findings(state)
        if _has_errors(hkidn) or _has_errors(hkvvb):
            return self._fail_init(state, dialog_id, None, "the dialog initialisation segments are invalid")
        bank_code = (hkidn.get("Kreditinstitutskennung") or {}).get("Kreditinstitutscode")
        if bank_code != self.bank.bank_code:
            self._reject(state, Finding(rules.DLG_BANK, f"Kreditinstitutscode {bank_code}, this bank is {self.bank.bank_code}", "HKIDN", hkidn.number, "2"))
            return self._fail_init(state, dialog_id, None, "wrong bank")
        if hkvvb.get("Dialogsprache") not in ("0", "1"):
            self._reject(state, Finding(rules.DLG_LANGUAGE, f"Dialogsprache {hkvvb.get('Dialogsprache')}; supported: 0 (default), 1 (German)", "HKVVB", hkvvb.number, "4"))
            return self._fail_init(state, dialog_id, None, "language")

        anonymous = hkidn["Kunden-ID"] == ANONYMOUS_CUSTOMER
        if anonymous:
            return self._initialise_anonymous(state, dialog_id, hkidn, hkvvb, now)
        signature = self._verify_security(state, None, hkidn)
        if signature is None or signature.user is None:
            return self._fail_init(state, dialog_id, None, "security check failed")
        user = signature.user
        if not self._product_allowed(state, hkvvb):
            return self._fail_init(state, dialog_id, signature, "product not registered")

        hksyn = _first(incoming, "HKSYN")
        system_id = str(hkidn["Kundensystem-ID"])
        if system_id == "0" and hksyn is None and hkidn["Kundensystem-Status"] == "1":
            self._reject(state, Finding(rules.DLG_SYSTEM_ID, "Kundensystem-ID 0 is only allowed with HKSYN (synchronisation)", "HKIDN", hkidn.number, "4"))
            return self._fail_init(state, dialog_id, signature, "no system id")
        if system_id != "0" and not self._known_system_id(system_id):
            self._reject(state, Finding(rules.DLG_SYSTEM_ID, f"Kundensystem-ID {system_id!r} was not issued by this bank", "HKIDN", hkidn.number, "4"))
            return self._fail_init(state, dialog_id, signature, "unknown system id")
        if signature.function != "999" and self.bank.method(signature.function) is None:
            return self._fail_init(state, dialog_id, signature, "method")

        dialog = Dialog(dialog_id, user, system_id, signature.function, str(hkvvb["Produktbezeichnung"]), 1, self.clock.monotonic())
        state.trace.event(f"dialog {dialog_id} opened for {user.login} ({'one-step 999' if signature.function == '999' else 'two-step ' + signature.function})")
        if self._fire_faults(state, user):
            return self._respond(state, dialog, signature, now)
        reply.add(hkvvb.number, ok("0020", "Dialoginitialisierung erfolgreich"))
        allowed = ["999", *user.tan_methods]
        reply.add(hkvvb.number, ok("3920", params=tuple(allowed[:10])))
        if hksyn is not None and not _has_errors(hksyn):
            self._synchronise(state, hksyn, user)

        hktan = _first(incoming, "HKTAN")
        bpd_due = _int(hkvvb["BPD-Version"]) < self.bank.bpd_version
        upd_due = _int(hkvvb["UPD-Version"]) < self.bank.upd_version

        def finish_login(target: Reply, ref: int | None) -> None:
            dialog.authenticated = True
            self.login_sca_done.add((user.login, dialog.system_id))
            if bpd_due:
                target.data.extend(self._bpd(hkvvb.number))
            if upd_due:
                target.data.extend(params.upd(self.bank, user, self.ledger, self.offered, self.registry, hkvvb.number))

        if signature.function == "999":
            # [PINTAN] B.4.3.3 "Ausgangszustand": BPD and the allowed methods (3920), no UPD.
            if bpd_due:
                reply.data.extend(self._bpd(hkvvb.number))
            if hktan is not None:
                self._reject(state, Finding(rules.SCA_PROCESS, "HKTAN is not used in a one-step (999) dialog", "HKTAN", hktan.number))
        elif hktan is None:
            self._reject(state, Finding(rules.SEC_STRONG_AUTH, "a two-step dialog must start with HKTAN (TAN-Prozess 4, Segmentkennung HKIDN)", "message", None))
            return self._fail_init(state, dialog_id, signature, "strong authentication required")
        elif not _has_errors(hktan):
            if hktan["TAN-Prozess"] != "4" or (hktan.get("Segmentkennung") or "HKIDN") != "HKIDN":
                self._reject(state, Finding(rules.SCA_PROCESS, f"dialog initialisation needs TAN-Prozess 4 with Segmentkennung HKIDN, got {hktan['TAN-Prozess']}/{hktan.get('Segmentkennung')}", "HKTAN", hktan.number, "2"))
                return self._fail_init(state, dialog_id, signature, "wrong HKTAN")
            method = self.bank.method(signature.function)
            assert method is not None
            if self._login_sca_needed(user, dialog.system_id):
                medium = self._medium(state, hktan, method, user)
                if medium is None:
                    return self._fail_init(state, dialog_id, signature, "medium")
                self._challenge(state, dialog, hktan, method, user, "HKIDN", "Anmeldung (Demobank)", finish_login, medium or None)
            else:
                self._no_sca_needed(state, hktan)
                finish_login(reply, hkvvb.number)
        self.dialogs.add(dialog)
        self._process_orders(state, dialog, now, skip=INIT_CODES)
        return self._respond(state, dialog, signature, now)

    def _initialise_anonymous(self, state: _State, dialog_id: str, hkidn: Decoded, hkvvb: Decoded, now: dt.datetime) -> Outcome:
        incoming, reply = state.incoming, state.reply
        if incoming.find("HNSHK"):
            state.trace.event("anonymous dialog carries a signature; it is ignored ([Formals] C.5)")
        dialog = Dialog(dialog_id, None, "0", "999", str(hkvvb["Produktbezeichnung"]), 1, self.clock.monotonic())
        state.trace.event(f"anonymous dialog {dialog_id} opened")
        if self._fire_faults(state, None):
            return self._respond(state, dialog, None, now)
        reply.add(hkvvb.number, ok("0020", "Dialoginitialisierung erfolgreich"))
        if _int(hkvvb["BPD-Version"]) < self.bank.bpd_version:
            reply.data.extend(self._bpd(hkvvb.number))
        for segment in incoming.segments:
            if isinstance(segment, Decoded) and segment.definition.code == "HKSYN":
                self._reject(state, Finding(rules.DLG_ANON_SYNC, "HKSYN in an anonymous dialog", "HKSYN", segment.number))
        self.dialogs.add(dialog)
        self._process_orders(state, dialog, now, skip=INIT_CODES)
        return self._respond(state, dialog, None, now)

    def _fail_init(self, state: _State, dialog_id: str, signature: Signature | None, why: str) -> Outcome:
        state.trace.event(f"dialog initialisation failed: {why}; no dialog was opened")
        _end_with_failure(state.reply)
        return self._respond(state, None, signature, self.clock.now(), dialog_id=dialog_id)

    # -------------------------------------------------------- dialog follow-up

    def _continue(self, state: _State, now: dt.datetime) -> Outcome:
        incoming = state.incoming
        dialog, expired = self.dialogs.get(incoming.dialog_id, self.clock.monotonic())
        state.pointer = f"{incoming.dialog_id}#{incoming.number}"
        if dialog is None:
            rule = rules.DLG_TIMEOUT if expired else rules.DLG_UNKNOWN
            detail = f"dialog {incoming.dialog_id} expired after {self.timeout_s} s without a message" if expired else f"dialog {incoming.dialog_id} is unknown or already ended"
            raise Abort(Finding(rule, detail), incoming.dialog_id, incoming.number)
        if incoming.number != dialog.last_message + 1:
            self.dialogs.remove(dialog.id)
            raise Abort(Finding(rules.DLG_MSG_NUMBER, f"message number {incoming.number}, expected {dialog.last_message + 1}; dialog ended"), dialog.id, incoming.number)
        user = dialog.user
        if user is not None and user.expire_after_messages and dialog.messages >= user.expire_after_messages:
            self.dialogs.remove(dialog.id)
            raise Abort(Finding(rules.DLG_TIMEOUT, f"scenario expire_after_messages={user.expire_after_messages}: the dialog timed out"), dialog.id, incoming.number)
        dialog.last_message = incoming.number
        dialog.messages += 1
        dialog.last_activity = self.clock.monotonic()

        signature = None
        if not dialog.anonymous:
            signature = self._verify_security(state, dialog, None)
            if signature is None:
                self.dialogs.remove(dialog.id)
                _end_with_failure(state.reply)
                state.trace.event(f"dialog {dialog.id} ended: security check failed")
                return self._respond(state, None, None, now, dialog_id=dialog.id)
        if self._fire_faults(state, user):
            return self._respond(state, dialog, signature, now)
        self._segment_findings(state)
        self._process_orders(state, dialog, now, skip=())
        return self._respond(state, dialog, signature, now)

    # ------------------------------------------------------------- security

    def _verify_security(self, state: _State, dialog: Dialog | None, hkidn: Decoded | None) -> Signature | None:
        """Checks envelope, signature and PIN ([PINTAN] B.9). Returns None after recording the rejection."""
        incoming = state.incoming
        heads, tails = incoming.find("HNSHK"), incoming.find("HNSHA")

        def fail(rule: rules.Rule, detail: str, segment: Decoded | None = None, element: str = "", params: tuple[str, ...] = ()) -> None:
            number = segment.number if segment else None
            location = f"{segment.label} #{segment.number}" if segment else "message"
            self._reject(state, Finding(rule, detail, location, number, element, params=params), message=segment is None)

        if incoming.encryption is None:
            fail(rules.MSG_NOT_ENCRYPTED, "the message has no HNVSK/HNVSD envelope")
            return None
        profile = incoming.encryption["Sicherheitsprofil"] or {}
        if profile.get("Sicherheitsverfahren, Code") != "PIN" or incoming.encryption["Sicherheitsfunktion, kodiert"] != "998":
            fail(rules.SEC_ENC_FUNCTION, f"HNVSK profile {profile} / function {incoming.encryption['Sicherheitsfunktion, kodiert']}")
            return None
        if not heads or not tails:
            fail(rules.SEC_MISSING, "no HNSHK/HNSHA pair")
            return None
        if len(heads) > 1 or len(tails) > 1:
            fail(rules.SEC_MULTI_SIGNATURE, f"{len(heads)} signature heads")
            return None
        head, tail = heads[0], tails[0]
        if _has_errors(head) or _has_errors(tail):
            return None
        profile = head["Sicherheitsprofil"]
        function = str(head["Sicherheitsfunktion, kodiert"])
        version = str(profile.get("Version des Sicherheitsverfahrens"))
        if profile.get("Sicherheitsverfahren, Code") != "PIN" or version not in ("1", "2"):
            fail(rules.SEC_PROFILE, f"profile {profile.get('Sicherheitsverfahren, Code')}:{version}", head, "2")
            return None
        if (version == "1") != (function == "999"):
            fail(rules.SEC_PROFILE, f"profile version {version} does not fit Sicherheitsfunktion {function} (1 = one-step 999, 2 = two-step)", head, "2")
            return None
        if head["Sicherheitskontrollreferenz"] != tail["Sicherheitskontrollreferenz"]:
            fail(rules.SEC_CONTROL_REF, f"HNSHK {head['Sicherheitskontrollreferenz']!r} vs HNSHA {tail['Sicherheitskontrollreferenz']!r}", tail, "2")
            return None
        login = str((head["Schlüsselname"] or {}).get("Benutzerkennung"))
        system_id = str((head["Sicherheitsidentifikation, Details"] or {}).get("Identifizierung der Partei") or "")
        signature_values = tail.get("Benutzerdefinierte Signatur") or {}
        pin, tan = signature_values.get("PIN"), signature_values.get("TAN")
        if dialog is not None:
            if dialog.user is None or login != dialog.user.login:
                fail(rules.SEC_USER_MISMATCH, f"Benutzerkennung {login!r}, the dialog belongs to {dialog.user.login if dialog.user else 'anonymous'}", head, "12,2")
                return None
            if function != dialog.security_function:
                fail(rules.SEC_FUNCTION, f"Sicherheitsfunktion {function}; this dialog was opened with {dialog.security_function}", head, "3")
                return None
            if system_id != dialog.system_id and dialog.system_id != "0":
                fail(rules.SEC_USER_MISMATCH, f"Kundensystem-ID {system_id!r}, dialog has {dialog.system_id!r}", head, "7,3")
                return None
        if pin is None:
            fail(rules.SEC_PIN_MISSING, "Benutzerdefinierte Signatur has no PIN", tail, "4")
            return None
        user = self.bank.user(login)
        if user is not None and login in self.locked:
            fail(rules.SEC_PIN_LOCKED, f"user {login} is locked", None)
            return None
        if user is None or pin != user.pin:
            failures = self.pin_failures.get(login, 0) + 1
            self.pin_failures[login] = failures
            reason = "unknown user" if user is None else f"wrong PIN, attempt {failures} of {self.bank.pin_attempts}"
            state.trace.event(f"PIN check failed for {login!r}: {reason}")
            if user is not None and failures >= self.bank.pin_attempts:
                self.locked.add(login)
                fail(rules.SEC_PIN_LOCKING, f"{reason}; user {login} is now locked", None, params=(str(failures),))
            else:
                fail(rules.SEC_PIN_WRONG, reason, tail, "4,1")
            return None
        self.pin_failures.pop(login, None)
        if function != "999":
            method = self.bank.method(function)
            if method is None or function not in user.tan_methods:
                allowed = tuple(["999", *user.tan_methods][:10])
                fail(rules.SEC_METHOD_NOT_ALLOWED, f"Sicherheitsfunktion {function} is not allowed for {login}; allowed: {', '.join(allowed)}", None, params=allowed)
                return None
        hktan = _first(incoming, "HKTAN")
        if tan and not (hktan is not None and hktan.get("TAN-Prozess") == "2"):
            state.reply.add(tail.number, from_finding(Finding(rules.SEC_TAN_IN_SIGNATURE, "TAN in HNSHA without HKTAN TAN-Prozess 2", f"HNSHA #{tail.number}", tail.number, "4,2", Severity.WARNING), state.pointer))
            tan = None
        signature = Signature(user, function, version, system_id, tan, True)
        state.signature = signature
        return signature

    def _product_allowed(self, state: _State, hkvvb: Decoded) -> bool:
        products = self.bank.registered_products
        product = str(hkvvb["Produktbezeichnung"])
        if "*" in products or product in products:
            return True
        self._reject(state, Finding(rules.SEC_PRODUCT, f"product {product!r} is not in registered_products", "HKVVB", None, "5"), message=True)
        state.reply.add(hkvvb.number, ok("3078"), ok("3079"))
        return False

    def _known_system_id(self, system_id: str) -> bool:
        # IDs survive a server restart: anything in this bank's own format is accepted.
        return system_id in self.issued_system_ids or (system_id.startswith(f"{self.bank.id.upper()}SYS") and system_id[len(self.bank.id) + 3 :].isdigit())

    def _synchronise(self, state: _State, hksyn: Decoded, user: UserConfig) -> None:
        mode = hksyn["Synchronisierungsmodus"]
        if mode != "0":
            self._reject(state, Finding(rules.DLG_SYNC_MODE, f"Synchronisierungsmodus {mode}", "HKSYN", hksyn.number, "2"))
            return
        system_id = f"{self.bank.id.upper()}SYS{self._counter + 1:07d}"
        self._counter += 1
        self.issued_system_ids.add(system_id)
        state.reply.data_segment(self._def("HISYN", 4), {"Kundensystem-ID": system_id}, hksyn.number)
        state.reply.add(hksyn.number, ok("0020", "Kundensystem-ID vergeben"))
        state.trace.event(f"issued customer system ID {system_id} to {user.login}")

    def _login_sca_needed(self, user: UserConfig, system_id: str) -> bool:
        if user.sca_on_login == "always":
            return True
        if user.sca_on_login == "never":
            return False
        return (user.login, system_id) not in self.login_sca_done

    # ------------------------------------------------------------- faults

    def _fire_faults(self, state: _State, user: UserConfig | None) -> bool:
        """Applies [[fault]] rules for code faults; transport faults are read by :meth:`transport_faults`."""
        fired = False
        for index, fault in enumerate(self.bank.faults):
            target = self._fault_target(fault, state, user)
            if target is False:
                continue
            hits = self.fault_hits.get(index, 0) + 1
            self.fault_hits[index] = hits
            if fault.occurrence and hits != fault.occurrence:
                continue
            state.trace.event(f"fault [[fault]] #{index} fired (occurrence {hits})")
            state.trace.findings.append(Finding(rules.FAULT_INJECTED, f"fault #{index}: {fault}", "message", None))
            if fault.code is not None:
                fired = True
                code = Code(fault.code, f"{fault.text} ({rules.FAULT_INJECTED.id}, {state.pointer})"[:80])
                state.reply.add(target if isinstance(target, int) else None, code)
            state.fault = fault
        return fired

    def _fault_target(self, fault: FaultConfig, state: _State, user: UserConfig | None) -> int | None | bool:
        if fault.user is not None and (user is None or user.login != fault.user):
            return False
        if fault.segment is None:
            return None
        for segment in state.incoming.segments:
            if isinstance(segment, Decoded) and segment.definition.code == fault.segment:
                return segment.number
        return False

    # ------------------------------------------------------- business orders

    def _process_orders(self, state: _State, dialog: Dialog, now: dt.datetime, skip: tuple[str, ...]) -> None:
        incoming, reply = state.incoming, state.reply
        rejected = {n for n, codes in reply.segment_codes.items() if any(c.is_error for c in codes)}
        hktan = _first(incoming, "HKTAN")
        hktan_used = False
        tan_orders = 0
        for segment in incoming.segments:
            if isinstance(segment, Unknown) or segment.number in rejected:
                continue
            code = segment.definition.code
            if code in skip or code in ADMIN_SEGMENTS and code not in ("HKEND", "HKSYN"):
                continue
            if code == "HKEND":
                self._end(state, dialog, segment)
                continue
            if code == "HKSYN":
                self._reject(state, Finding(rules.DLG_INIT_TWICE, "HKSYN is only allowed in a dialog initialisation", "HKSYN", segment.number))
                continue
            if code == "HKTAN":
                if segment.get("TAN-Prozess") in ("2", "S"):
                    self._second_step(state, dialog, segment)
                continue
            if code == "HKVPA" or (code == "HKVPP" and _vop_subject_in(incoming)):
                continue  # handled together with the payment order
            if dialog.anonymous:
                self._reject(state, Finding(rules.DLG_ANON_ORDER, f"{code} needs a personalised dialog", f"{segment.label} #{segment.number}", segment.number))
                continue
            if not dialog.authenticated and dialog.two_step:
                self._reject(state, Finding(rules.SCA_NOT_PENDING, f"{code}: the login is still waiting for strong customer authentication", f"{segment.label} #{segment.number}", segment.number))
                continue
            if code == "HKVPP":
                self._vop_poll(state, dialog, segment, now)
                continue
            assert dialog.user is not None
            needs_tan = self.bank.tan_required.get(code, False)
            if not dialog.two_step and code != "HKTAB":
                self._reject(state, Finding(rules.SCA_ONE_STEP, f"{code} in a one-step (999) dialog", f"{segment.label} #{segment.number}", segment.number))
                continue
            context = Context(self.bank, self.ledger, dialog, dialog.user, segment, self.registry, now, self.next_id)
            try:
                order = TRANSACTIONS[code].handler(context)
            except Rejected as rejection:
                self._reject(state, rejection.finding)
                continue
            if order.vop_subject is not None and self.bank.vop and "HKVPP" in self.offered:
                if not self._verify_payee(state, dialog, segment, order, hktan, now):
                    hktan_used = hktan_used or hktan is not None
                    continue
            if needs_tan and dialog.user.exempt_below is not None and order.amount is not None and order.amount < dialog.user.exempt_below:
                state.trace.event(f"{code}: amount {order.amount} below exempt_below {dialog.user.exempt_below}: no SCA (PSD2 exemption)")
                needs_tan = False
            if not needs_tan:
                if hktan is not None and hktan.get("TAN-Prozess") == "4" and hktan.get("Segmentkennung") == code and not hktan_used:
                    self._no_sca_needed(state, hktan)
                    hktan_used = True
                order.execute(reply, segment.number)
                state.trace.event(f"{code} executed: {order.summary}")
                continue
            tan_orders += 1
            if tan_orders > 1:
                self._reject(state, Finding(rules.SCA_ONE_ORDER, f"second order needing a TAN ({code})", f"{segment.label} #{segment.number}", segment.number))
                continue
            if hktan is None or hktan.get("TAN-Prozess") != "4":
                self._reject(state, Finding(rules.SCA_NO_HKTAN, f"{code} needs a TAN: send HKTAN with TAN-Prozess 4 and Segmentkennung {code} in the same message", f"{segment.label} #{segment.number}", segment.number))
                continue
            if hktan.get("Segmentkennung") not in (code, None):
                self._reject(state, Finding(rules.SCA_SEGMENT_REF, f"HKTAN Segmentkennung {hktan.get('Segmentkennung')!r}, the order is {code}", f"HKTAN #{hktan.number}", hktan.number, "3"))
                continue
            if dialog.pending is not None:
                self._reject(state, Finding(rules.SCA_NOT_PENDING, f"order {dialog.pending.reference} still waits for its TAN; no new TAN process ([PINTAN] B.6.1, 0030)", f"{segment.label} #{segment.number}", segment.number))
                continue
            method = self.bank.method(dialog.security_function)
            assert method is not None
            medium = self._medium(state, hktan, method, dialog.user)
            if medium is None:
                continue
            hktan_used = True
            self._challenge(state, dialog, hktan, method, dialog.user, code, order.summary, order.execute, medium or None)
        if hktan is not None and hktan.get("TAN-Prozess") == "4" and not hktan_used and "HKTAN" not in skip and hktan.number not in rejected:
            self._reject(state, Finding(rules.SCA_SEGMENT_REF, f"HKTAN refers to {hktan.get('Segmentkennung')!r} but no such order is in the message", f"HKTAN #{hktan.number}", hktan.number, "3"))

    def _medium(self, state: _State, hktan: Decoded, method: TanMethod, user: UserConfig) -> str | None:
        """The TAN medium for the challenge ("" if none applies), or None if the request was rejected."""
        name = hktan.get("Bezeichnung des TAN-Mediums")
        if name is None:
            if method.needs_medium and len(user.tan_media) > 1:
                self._reject(state, Finding(rules.SCA_MEDIUM, "the method needs 'Bezeichnung des TAN-Mediums' (several media)", f"HKTAN #{hktan.number}", hktan.number, "12"))
                return None
            return user.tan_media[0].name if method.needs_medium and user.tan_media else ""
        if name not in [m.name for m in user.tan_media]:
            self._reject(state, Finding(rules.SCA_MEDIUM, f"TAN medium {name!r} unknown; known: {', '.join(m.name for m in user.tan_media) or 'none'}", f"HKTAN #{hktan.number}", hktan.number, "12"))
            return None
        return str(name)

    def _challenge(self, state: _State, dialog: Dialog, hktan: Decoded, method: TanMethod, user: UserConfig, order_code: str, summary: str, execute: Any, medium: str | None) -> None:
        tan_procedure = procedure(method)
        challenge = tan_procedure.challenge(method, user, summary, medium)
        reference = self.next_id("TAN")
        dialog.pending = PendingOrder(reference, order_code, method, challenge, execute, self.clock.monotonic(), summary, medium=medium)
        values: dict[str, Any] = {"TAN-Prozess": "4", "Auftragsreferenz": reference, "Challenge": challenge.text}
        if challenge.hhd_uc is not None:
            values["Challenge HHD_UC"] = challenge.hhd_uc
        if medium:
            values["Bezeichnung des TAN-Mediums"] = medium
        state.reply.data_segment(self._def("HITAN", hktan.definition.version), values, hktan.number)
        code = ok("3955") if tan_procedure.decoupled else ok("0030")
        state.reply.add(hktan.number, code)
        state.trace.event(f"{order_code}: strong customer authentication required, reference {reference}, method {method.function} ({method.kind})")

    def _no_sca_needed(self, state: _State, hktan: Decoded) -> None:
        """[PINTAN] B.4.3.3 step 2b (A): 3076 and a dummy HITAN with noref/nochallenge."""
        state.reply.data_segment(self._def("HITAN", hktan.definition.version), {"TAN-Prozess": "4", "Auftragsreferenz": NOREF, "Challenge": NOCHALLENGE}, hktan.number)
        state.reply.add(hktan.number, ok("3076"))
        state.trace.event("no strong customer authentication needed (3076)")

    def _second_step(self, state: _State, dialog: Dialog, hktan: Decoded) -> None:
        reply, process = state.reply, hktan["TAN-Prozess"]
        reference = str(hktan.get("Auftragsreferenz"))
        location = f"HKTAN #{hktan.number}"

        def reject(rule: rules.Rule, detail: str, element: str = "") -> None:
            self._reject(state, Finding(rule, detail, location, hktan.number, element))

        pending = dialog.pending
        if pending is None or pending.reference != reference:
            if reference in self.used_references:
                reject(rules.SCA_TAN_USED, f"order {reference} was already authorised and executed", "6")
            else:
                reject(rules.SCA_ORDER_UNKNOWN, f"Auftragsreferenz {reference!r} is not pending in dialog {dialog.id}", "6")
            return
        if self.clock.monotonic() - pending.created > self.bank.tan_timeout_s:
            dialog.pending = None
            reject(rules.SCA_TIMEOUT, f"the TAN for {reference} arrived after {self.bank.tan_timeout_s} s")
            return
        tan_procedure = procedure(pending.method)
        version = hktan.definition.version
        if process == "S":
            if not tan_procedure.decoupled:
                reject(rules.SCA_NOT_DECOUPLED, f"method {pending.method.function} is not decoupled", "2")
                return
            assert dialog.user is not None
            pending.polls += 1
            if pending.polls <= dialog.user.decoupled_polls:
                reply.data_segment(self._def("HITAN", version), {"TAN-Prozess": "S", "Auftragsreferenz": reference, "Challenge": NOCHALLENGE}, hktan.number)
                reply.add(hktan.number, ok("3956"))
                state.trace.event(f"decoupled approval for {reference} still pending (poll {pending.polls} of {dialog.user.decoupled_polls})")
                return
            outcome = dialog.user.decoupled_outcome
            if outcome != "approved":
                dialog.pending = None
                rule = rules.SCA_TIMEOUT if outcome == "expired" else rules.SCA_DECOUPLED_REJECTED
                reject(rule, f"scenario decoupled outcome '{outcome}' for {reference}")
                return
        else:
            if tan_procedure.decoupled:
                reject(rules.SCA_PROCESS, "decoupled methods use TAN-Prozess S, not 2", "2")
                return
            tan = state.signature.tan if state.signature else None
            assert dialog.user is not None
            if not tan:
                reject(rules.SCA_TAN_MISSING, "HKTAN TAN-Prozess 2 without a TAN in HNSHA")
                return
            if not tan_procedure.verify(dialog.user, tan):
                reject(rules.SCA_TAN_WRONG, f"TAN does not match (scenario TAN has {len(dialog.user.tan)} characters)")
                return
        dialog.pending = None
        self.used_references.add(reference)
        reply.data_segment(self._def("HITAN", version), {"TAN-Prozess": process, "Auftragsreferenz": reference}, hktan.number)
        reply.add(hktan.number, ok("0900"))
        state.trace.event(f"{pending.order_code} {reference} authorised; executing")
        pending.execute(reply, hktan.number)

    def _end(self, state: _State, dialog: Dialog, hkend: Decoded) -> None:
        if hkend["Dialog-ID"] != dialog.id:
            self._reject(state, Finding(rules.DLG_END_ID, f"HKEND names {hkend['Dialog-ID']}, the message belongs to {dialog.id}", f"HKEND #{hkend.number}", hkend.number, "2"))
            return
        self.dialogs.remove(dialog.id)
        state.reply.add(hkend.number, ok("0020"))
        state.reply.message_codes = [ok("0100")]
        state.reply.ends_dialog = True
        state.trace.event(f"dialog {dialog.id} ended by HKEND")

    # --------------------------------------------------- Verification of Payee

    def _verify_payee(self, state: _State, dialog: Dialog, segment: Decoded, order: Order, hktan: Decoded | None, now: dt.datetime) -> bool:
        """[VOP] C.10.7 / E.8.1. True if the order may continue to SCA/execution."""
        incoming, reply = state.incoming, state.reply
        hkvpp, hkvpa = _first(incoming, "HKVPP"), _first(incoming, "HKVPA")
        assert order.pain is not None and order.vop_subject is not None
        digest = vop.order_digest(order.pain)
        location = f"{segment.label} #{segment.number}"
        if hkvpa is not None:
            vop_id = hkvpa.get("VOP-ID")
            check = self.vop_checks.get(vop_id) if isinstance(vop_id, bytes) else None
            if check is None or check.used or not check.complete:
                self._reject(state, Finding(rules.BIZ_VOP_ID, f"VOP-ID {vop_id!r} unknown, already used or not complete", f"HKVPA #{hkvpa.number}", hkvpa.number, "2"))
                self._reject(state, Finding(rules.BIZ_VOP_ID, "order not executed: HKVPA invalid", location, segment.number))
                return False
            if check.digest != digest:
                self._reject(state, Finding(rules.BIZ_VOP_ORDER, "the pain.001 differs from the one checked with HKVPP", location, segment.number))
                return False
            check.used = True
            reply.add(hkvpa.number, ok("0020", "Ausführungsauftrag zum Namensabgleich angenommen"))
            state.trace.event(f"VoP confirmed with HKVPA ({vop_id!r})")
            return True
        if hkvpp is None:
            if self.bank.vop_required:
                self._reject(state, Finding(rules.BIZ_VOP_REQUIRED, f"{segment.definition.code} without HKVPP/HKVPA", location, segment.number))
                return False
            state.trace.event("payment without Verification of Payee accepted (vop_required = false, migration phase)")
            return True
        results, polls = vop.run(self.bank, self.ledger, order.vop_subject)
        failed = [r.creditor_iban for r in results if r.result == vop.FAILED]
        if failed:
            self._reject(state, Finding(rules.BIZ_VOP_FAILED, f"scenario payee vop = 'failed' for {', '.join(failed)}", f"HKVPP #{hkvpp.number}", hkvpp.number))
            self._refuse_hktan(state, hktan)
            return False
        report = "pain002" if self.bank.vop_report == "pain002" and _accepts_pain002(hkvpp) else "deg"
        check = vop.VopCheck(
            self.next_id("VOP").encode(), self.next_id("POLL").encode(), digest, order.vop_subject, results, polls, segment.definition.code, now, report=report,
        )
        self.vop_checks[check.vop_id] = check
        dialog.vop_checks[check.polling_id] = check
        reply.data_segment(self._def("HIVPP", 1), vop.hivpp_values(check, self.bank.bic, self.next_id("PSR"), now), hkvpp.number)
        summary = ", ".join(f"{r.creditor_iban}: {r.result}" for r in results)
        if not check.complete:
            reply.add(hkvpp.number, ok("3093"))
            self._refuse_hktan(state, hktan)
            state.trace.event(f"VoP pending for {polls} poll(s); Polling-ID {check.polling_id!r}")
            return False
        state.trace.event(f"VoP results: {summary}")
        if check.all_match:
            reply.add(hkvpp.number, ok("0025"), ok("3091"))
            check.used = True
            return True
        reply.add(hkvpp.number, ok("3090"))
        self._refuse_hktan(state, hktan)
        return False

    def _refuse_hktan(self, state: _State, hktan: Decoded | None) -> None:
        if hktan is not None:
            state.reply.add(hktan.number, ok("3945"))

    def _vop_poll(self, state: _State, dialog: Dialog, hkvpp: Decoded, now: dt.datetime) -> None:
        polling_id = hkvpp.get("Polling-ID")
        check = dialog.vop_checks.get(polling_id) if isinstance(polling_id, bytes) else None
        if check is None:
            self._reject(state, Finding(rules.BIZ_VOP_POLLING, f"Polling-ID {polling_id!r} unknown in dialog {dialog.id} (HKVPP alone is only a poll)", f"HKVPP #{hkvpp.number}", hkvpp.number, "3"))
            return
        check.pending_polls -= 1
        state.reply.data_segment(self._def("HIVPP", 1), vop.hivpp_values(check, self.bank.bic, self.next_id("PSR"), now), hkvpp.number)
        if not check.complete:
            state.reply.add(hkvpp.number, ok("3093"))
            return
        state.reply.add(hkvpp.number, ok("3094"))
        if not check.all_match:
            state.reply.add(hkvpp.number, ok("3090"))
        state.trace.event("VoP complete after polling: " + ", ".join(f"{r.creditor_iban}: {r.result}" for r in check.results))

    # --------------------------------------------------------------- output

    def _segment_findings(self, state: _State) -> None:
        for segment in state.incoming.segments:
            if isinstance(segment, Unknown):
                versions = self.registry.versions(segment.code)
                offered = self.offered.get(segment.code, ())
                rule = rules.MSG_SEGMENT_OUTDATED if offered and segment.version < min(offered) else rules.MSG_SEGMENT_UNKNOWN
                hint = f"offered versions: {', '.join(map(str, offered))}" if offered else ("known versions: " + ", ".join(map(str, versions)) if versions else "not offered by this bank")
                self._reject(state, Finding(rule, f"{segment.code}:{segment.version} ({hint})", f"{segment.code}:{segment.version} #{segment.number}", segment.number, "1,3"))
                continue
            for finding in segment.findings:
                self._reject(state, finding)
            code = segment.definition.code
            if code in ("HNSHK", "HNSHA") or code in ADMIN_SEGMENTS:
                continue
            if segment.definition.version not in self.offered.get(code, ()):
                offered = self.offered.get(code, ())
                rule = rules.MSG_SEGMENT_OUTDATED if offered and segment.definition.version < min(offered) else rules.MSG_SEGMENT_UNKNOWN
                self._reject(state, Finding(rule, f"{segment.label} is not offered by bank {self.bank.id} (offered: {', '.join(map(str, offered)) or 'none'})", f"{segment.label} #{segment.number}", segment.number, "1,3"))

    def _reject(self, state: _State, finding: Finding, message: bool = False) -> None:
        state.trace.finding(finding)
        code = from_finding(finding, state.pointer)
        state.reply.add(None if message or finding.segment_number is None else finding.segment_number, code)

    def _bpd(self, reference: int | None) -> list[Any]:
        return params.bpd(self.bank, self.offered, self.registry, self.url, self.max_bytes, self.timeout_s, reference)

    def _def(self, code: str, version: int) -> Any:
        definition = self.registry.find(code, version)
        assert definition is not None, f"{code}:{version}"
        return definition

    def _respond(self, state: _State, dialog: Dialog | None, signature: Signature | None, now: dt.datetime, dialog_id: str | None = None) -> Outcome:
        incoming, reply = state.incoming, state.reply
        dialog_id = dialog_id or (dialog.id if dialog else incoming.dialog_id)
        hirmg = self._def("HIRMG", 2)
        hirms = self._def("HIRMS", 2)
        segments = [DataSegment(hirmg, {"Rückmeldung": envelope.rueckmeldungen(reply.summary_codes(), False)}, None)]
        for number in sorted(reply.segment_codes):
            codes = reply.segment_codes[number]
            segments.append(DataSegment(hirms, {"Rückmeldung": envelope.rueckmeldungen(codes, True)}, number))
        segments.extend(reply.data)
        security = None
        if incoming.encryption is not None:
            user_id = signature.user.login if signature and signature.user else str(((incoming.encryption["Schlüsselname"] or {}).get("Benutzerkennung")) or "")
            security = Security(
                profile_version=signature.profile_version if signature else "1",
                security_function=signature.function if signature else "999",
                bank_code=self.bank.bank_code,
                user_id=user_id,
                system_id=dialog.system_id if dialog else "0",
                sign=self.bank.sign_responses and signature is not None,
            )
        # Bezugsnachricht carries the dialog ID the bank uses from now on ([PINTAN] F.2.2 b, [Formals] H.2.4).
        body = envelope.build(segments, dialog_id, incoming.number, (dialog_id, incoming.number), security, now)
        self._trace_message(state, signature, body, segments)
        fault = state.fault
        if fault is not None:
            return Outcome(None if fault.close_connection else body, fault.http_status or 200, fault.delay_ms, fault.close_connection)
        return Outcome(body)

    def _abort(self, raw: bytes, abort: Abort, trace: MessageTrace, state: _State | None) -> Outcome:
        trace.dialog = abort.dialog_id
        trace.number = abort.number
        pointer = f"{abort.dialog_id}#{abort.number}"
        trace.finding(abort.finding)
        trace.event("message cannot be processed: answered with the abort message ([Formals] B.7.6)")
        body = envelope.abort_message(abort, pointer)
        head = [f"=== {trace.time}  bank {self.bank.id}  dialog {abort.dialog_id}  message {abort.number}  ({len(raw)} bytes)  ->"]
        ranges = state.incoming.secret_ranges if state else []
        head.append("  raw: " + printable(mask_ranges(raw, ranges)))
        trace.lines = head + trace.lines + ["  <- abort message", "  raw: " + printable(body)]
        trace.summary = f"{self.bank.id} {abort.dialog_id} #{abort.number} -> ABORT {abort.finding.rule.code} {abort.finding.rule.id}: {abort.finding.detail}"
        trace.direction_in = {"raw": mask_ranges(raw, ranges).decode("latin-1")}
        trace.direction_out = {"raw": body.decode("latin-1"), "codes": [abort.finding.rule.code, "9800"]}
        return Outcome(body)

    def _trace_message(self, state: _State, signature: Signature | None, body: bytes, segments: list[Any]) -> None:
        incoming, trace = state.incoming, state.trace
        masked = mask_ranges(incoming.raw, incoming.secret_ranges)
        pin_ok = signature is not None and signature.pin_ok

        def secret(name: str, value: str) -> str:
            if name == "PIN":
                return f"<PIN len={len(value)} {'ok' if pin_ok else 'not accepted'}>"
            return f"<{name} len={len(value)}>"

        head = [f"=== {trace.time}  bank {self.bank.id}  dialog {trace.dialog}  message {incoming.number}  ({len(incoming.raw)} bytes)  ->"]
        head.append("  raw: " + printable(masked))
        decoded_lines = []
        for segment in incoming.segments:
            if isinstance(segment, Unknown):
                decoded_lines.append(f"  #{segment.number} {segment.code}:{segment.version} (unknown to this server)")
            else:
                decoded_lines.append(f"  #{segment.number} {segment.label} {render_value(segment.values, '', secret)}")
        tail = ["  <- response"]
        for data in segments:
            ref = f" ref {data.reference}" if data.reference is not None else ""
            tail.append(f"  {data.definition.code}:{data.definition.version}{ref} {render_value(data.values)}")
        tail.append("  raw: " + printable(body))
        trace.lines = head + decoded_lines + trace.lines + tail
        codes = [c.code for c in state.reply.summary_codes()] + [c.code for codes in state.reply.segment_codes.values() for c in codes]
        labels = " ".join(s.label if isinstance(s, Decoded) else f"{s.code}:{s.version}?" for s in incoming.segments)
        trace.summary = f"{self.bank.id} {trace.dialog} #{incoming.number} {labels} -> {' '.join(codes)}"
        trace.direction_in = {
            "raw": masked.decode("latin-1"),
            "segments": [
                {"segment": s.label, "number": s.number, "values": _json(s.values)} if isinstance(s, Decoded) else {"segment": f"{s.code}:{s.version}", "number": s.number, "unknown": True}
                for s in incoming.segments
            ],
        }
        trace.direction_out = {
            "raw": body.decode("latin-1"),
            "message_codes": [c.code for c in state.reply.summary_codes()],
            "segment_codes": {str(n): [{"code": c.code, "text": c.text} for c in codes] for n, codes in state.reply.segment_codes.items()},
        }


def _json(values: dict[str, Any]) -> Any:
    return json_value(values)


def _end_with_failure(reply: Reply) -> None:
    """The dialog ends: keep the specific message codes and add 9800 ([Formals] B.7.5)."""
    codes = reply.message_codes or [ok("9050")]
    if not any(c.code == "9800" for c in codes):
        codes.append(ok("9800"))
    reply.message_codes = codes
    reply.ends_dialog = True


def _first(incoming: Incoming, code: str) -> Decoded | None:
    found = incoming.find(code)
    return found[0] if found else None


def _has_errors(segment: Decoded) -> bool:
    return any(f.severity is Severity.ERROR for f in segment.findings)


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _vop_subject_in(incoming: Incoming) -> bool:
    return any(isinstance(s, Decoded) and s.definition.code in vop.VOP_SUBJECTS for s in incoming.segments)


def _accepts_pain002(hkvpp: Decoded) -> bool:
    descriptors = (hkvpp.get("Unterstützte Payment Status Reports") or {}).get("Payment Status Report Descriptor", [])
    return vop.pain002_descriptor() in descriptors


def _url_host(host: str) -> str:
    if host in ("0.0.0.0", "::", ""):
        return "localhost"
    return f"[{host}]" if ":" in host else host


def _offer(bank: BankConfig, registry: Registry) -> dict[str, tuple[int, ...]]:
    """Customer segment versions this bank offers: all implemented ones unless [bank.offer] narrows them."""
    from .config import ConfigError

    codes = [*TRANSACTIONS, "HKTAN"]
    if bank.vop:
        codes += ["HKVPP", "HKVPA"]
    offered: dict[str, tuple[int, ...]] = {}
    for code in codes:
        known = tuple(v for v in registry.versions(code) if (d := registry.find(code, v)) is not None and d.sender == "K")
        # With an [bank.offer] table only the listed transactions are offered.
        wanted = bank.offer.get(code, () if bank.offer and code not in ("HKVPP", "HKVPA") else known)
        unknown = [v for v in wanted if v not in known]
        if unknown:
            raise ConfigError(f"bank {bank.id} offer.{code}", f"versions {unknown} are not implemented (implemented: {list(known)})")
        if wanted:
            offered[code] = tuple(wanted)
    if "HKTAN" not in offered:
        raise ConfigError(f"bank {bank.id} offer", "HKTAN must be offered (PIN/TAN two-step, [PINTAN] B.5)")
    for code in bank.offer:
        if code not in codes:
            raise ConfigError(f"bank {bank.id} offer.{code}", f"not a business transaction of this server: {', '.join(codes)}")
    return offered


class Server:
    """All configured banks; the transport hands every request to :meth:`handle`."""

    def __init__(self, config: ServerConfig, clock: Clock | None = None, registry: Registry | None = None) -> None:
        from .schema import default_registry

        self.config = config
        self.clock = clock or Clock(config.today)
        self.registry = registry or default_registry()
        self.banks = {b.id: BankRuntime(b, config, self.registry, self.clock) for b in config.banks}

    def handle(self, bank_id: str, raw: bytes, trace: MessageTrace) -> Outcome:
        return self.banks[bank_id].handle(raw, trace)

