"""Deterministic reconciliation helpers."""

import re
from decimal import Decimal, InvalidOperation

import pandas as pd
from rapidfuzz import fuzz

CSV_COLUMNS = {
    "bank_statement": "payment_id date supplier_name reference paid_amount remarks",
    "invoices": "invoice_id supplier_name invoice_date invoice_amount status",
    "credit_notes": "credit_note_id supplier_name invoice_id amount reason",
}
AMOUNT_COLUMNS = {"bank_statement": "paid_amount", "invoices": "invoice_amount", "credit_notes": "amount"}
TOLERANCE = Decimal("100")


def parse_csv(source, kind):
    """Read a CSV path or file object and convert its money column to Decimal."""
    frame = pd.read_csv(source, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    required = CSV_COLUMNS[kind].split()
    missing = set(required) - set(frame.columns)
    if missing:
        raise ValueError(f"{kind}: missing columns {', '.join(sorted(missing))}")
    frame = frame[required].apply(lambda column: column.str.strip())
    amount_column = AMOUNT_COLUMNS[kind]
    amounts = []
    for line, value in enumerate(frame[amount_column], start=2):
        try:
            amount = Decimal(value.replace(",", ""))
            if not amount.is_finite() or amount < 0 or amount != round(amount, 2):
                raise InvalidOperation
        except (InvalidOperation, ValueError) as error:
            raise ValueError(f"{kind} row {line}: invalid {amount_column} ({value!r})") from error
        amounts.append(amount)
    frame[amount_column] = amounts
    return frame


def normalize_reference(reference):
    """Make INV981, inv-981 and INV-000981 equivalent."""
    cleaned = re.sub(r"[^A-Z0-9]", "", reference.upper())
    return re.sub(r"[0-9]+", lambda group: group[0].lstrip("0") or "0", cleaned)


def supplier_key(name):
    return " ".join(name.casefold().split())


def match_payments(payments, invoices):
    """Return the payment, selected invoice (if any), method and review candidates."""
    invoice_rows = invoices.to_dict("records")
    for payment in payments.to_dict("records"):
        supplier = supplier_key(payment["supplier_name"])
        reference = normalize_reference(payment["reference"])
        candidates = [
            invoice for invoice in invoice_rows
            if supplier and supplier_key(invoice["supplier_name"]) == supplier
        ]
        exact = [
            invoice for invoice in candidates
            if reference and normalize_reference(invoice["invoice_id"]) == reference
        ]
        if len(exact) == 1:
            yield payment, exact[0], "Exact", []
            continue
        if exact:
            yield payment, None, "Ambiguous", [row["invoice_id"] for row in exact]
            continue

        # Compare invoice references only within the same supplier.
        scored = sorted(
            ((fuzz.ratio(reference, normalize_reference(row["invoice_id"])), row)
             for row in candidates if reference and normalize_reference(row["invoice_id"])),
            key=lambda pair: pair[0], reverse=True,
        )
        if not scored or scored[0][0] < 85:
            yield payment, None, "Unmatched", []
            continue
        best_score, best_invoice = scored[0]
        close = [row["invoice_id"] for score, row in scored if best_score - score <= 5]
        if len(close) > 1:
            yield payment, None, "Ambiguous", close
        else:
            yield payment, best_invoice, "Fuzzy", []


def compute_difference(invoice_amount, paid_amount, credit_amount=Decimal("0")):
    return invoice_amount - paid_amount - credit_amount


def lookup_credit_note(credit_notes, reference, invoice):
    """Verify a unique note for the matched supplier and invoice."""
    key = normalize_reference(reference)
    matches = [
        note for note in credit_notes.to_dict("records")
        if key and normalize_reference(note["credit_note_id"]) == key
        and supplier_key(note["supplier_name"]) == supplier_key(invoice["supplier_name"])
        and normalize_reference(note["invoice_id"]) == normalize_reference(invoice["invoice_id"])
    ]
    return matches[0] if len(matches) == 1 else None


def needs_email(difference):
    return difference is not None and abs(difference) >= TOLERANCE
