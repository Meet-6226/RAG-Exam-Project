from decimal import Decimal
from io import StringIO
from pathlib import Path

import pandas as pd
import pytest

from agent import reconcile
from comparison import compare_prototypes
from tools import compute_difference, lookup_credit_note, match_payments, needs_email, normalize_reference, parse_csv

DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.fixture
def samples():
    return tuple(parse_csv(DATA / f"{kind}.csv", kind) for kind in (
        "bank_statement", "invoices", "credit_notes",
    ))


def test_parse_csv_preserves_text_and_money():
    csv = StringIO('payment_id,date,supplier_name,reference,paid_amount,remarks\n'
                   '001,2026-11-01,Supplier,INV001,"52,300.10",\n')
    row = parse_csv(csv, "bank_statement").iloc[0]
    assert row.payment_id == "001"
    assert row.remarks == ""
    assert isinstance(row.paid_amount, Decimal)
    assert row.paid_amount == Decimal("52300.10")


def test_parse_csv_rejects_missing_columns():
    with pytest.raises(ValueError, match="missing columns"):
        parse_csv(StringIO("payment_id\n001\n"), "bank_statement")


@pytest.mark.parametrize("amount", ["NaN", "-1", "1.001"])
def test_parse_csv_rejects_invalid_money(amount):
    csv = StringIO(f"invoice_id,supplier_name,invoice_date,invoice_amount,status\n"
                   f"I1,Supplier,2026-11-01,{amount},Open\n")
    with pytest.raises(ValueError, match="invalid invoice_amount"):
        parse_csv(csv, "invoices")


@pytest.mark.parametrize(("reference", "expected"), [
    ("INV981", "INV981"), ("inv-981", "INV981"), ("INV-000981", "INV981"),
    (" INV / 001001 ", "INV1001"), ("CN-000", "CN0"),
])
def test_normalize_reference(reference, expected):
    assert normalize_reference(reference) == expected


def test_exact_and_fuzzy_matches(samples):
    payments, invoices, _ = samples
    matches = {payment["payment_id"]: (invoice, method)
               for payment, invoice, method, _ in match_payments(payments, invoices)}
    for payment_id, supplier in [
        ("PAY001", "Shivneri Grain Traders"), ("PAY002", "Krishna Dairy"), ("PAY003", "Konkan Agro"),
    ]:
        invoice, method = matches[payment_id]
        assert (invoice["invoice_id"], invoice["supplier_name"], method) == ("INV981", supplier, "Exact")
    assert matches["PAY004"][0]["invoice_id"] == "PKG1200"
    assert matches["PAY004"][1] == "Fuzzy"


def test_ambiguous_and_unmatched_payments(samples):
    payments, invoices, _ = samples
    matches = {payment["payment_id"]: (invoice, method, candidates)
               for payment, invoice, method, candidates in match_payments(payments, invoices)}
    assert matches["PAY009"] == (None, "Ambiguous", ["INV-555", "INV-00555"])
    assert matches["PAY010"] == (None, "Unmatched", [])


def test_near_tied_fuzzy_candidates_require_review():
    payments = pd.DataFrame([{"supplier_name": "Tea Co", "reference": "TEA1234X"}])
    invoices = pd.DataFrame([
        {"supplier_name": "Tea Co", "invoice_id": "TEA12340"},
        {"supplier_name": "Tea Co", "invoice_id": "TEA12341"},
    ])
    _, invoice, method, candidates = next(match_payments(payments, invoices))
    assert invoice is None
    assert method == "Ambiguous"
    assert candidates == ["TEA12340", "TEA12341"]


def test_difference():
    assert compute_difference(Decimal("53100"), Decimal("52300")) == Decimal("800")
    assert compute_difference(Decimal("53100"), Decimal("52300"), Decimal("800")) == 0
    assert compute_difference(Decimal("20.55"), Decimal("30.65")) == Decimal("-10.10")


def test_credit_note_verifies_id_supplier_and_invoice(samples):
    _, _, notes = samples
    invoice = {"supplier_name": "Sahyadri Foods", "invoice_id": "INV1301"}
    assert lookup_credit_note(notes, "CN 0044", invoice)["amount"] == Decimal("800")
    assert lookup_credit_note(notes, "CN 99", invoice) is None
    assert lookup_credit_note(notes, "CN 44", {**invoice, "supplier_name": "Krishna Dairy"}) is None
    assert lookup_credit_note(notes, "CN 44", {**invoice, "invoice_id": "INV1302"}) is None
    assert lookup_credit_note(pd.concat([notes, notes]), "CN 44", invoice) is None


@pytest.mark.parametrize(("difference", "expected"), [
    ("0", False), ("99.99", False), ("-99.99", False), ("100", True), ("-100", True),
])
def test_tolerance(difference, expected):
    assert needs_email(Decimal(difference)) is expected


def test_sample_reconciliation_without_ollama(samples):
    results = {row["payment_id"]: row for row in reconcile(*samples)}
    assert len(results) == 13
    assert results["PAY005"]["difference"] == Decimal("800")
    assert results["PAY006"]["status"] == "Balanced"
    assert results["PAY006"]["credit_note_id"] == "CN-44"
    assert results["PAY007"]["status"] == "Within tolerance"
    assert results["PAY008"]["status"] == "Overpayment"
    assert results["PAY011"]["credit_review"] and results["PAY011"]["credit_amount"] == 0
    assert results["PAY012"]["credit_review"] and results["PAY012"]["credit_amount"] == 0
    assert results["PAY013"]["status"] == "Short payment"


def test_assignment_projections():
    first, hybrid, savings = compare_prototypes()
    assert (first["Match error rate"], hybrid["Match error rate"]) == ("8.8%", "0.9%")
    assert (first["Arithmetic error rate"], hybrid["Arithmetic error rate"]) == ("3.7%", "0%")
    assert (first["Monthly cost (Rs.)"], hybrid["Monthly cost (Rs.)"]) == (1872, 252)
    assert (first["Monthly runtime (minutes)"], hybrid["Monthly runtime (minutes)"]) == (492, 72)
    assert savings == {"cost_savings": 1620, "time_savings": 420,
                       "exception_tokens_millions": Decimal("3.24"), "exception_cost": Decimal("194.40")}
