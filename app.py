"""Streamlit entry point for the Sahakar Bazaar reconciliation demo."""

from pathlib import Path

import pandas as pd
import streamlit as st

from agent import (
    apply_verified_note, draft_supplier_email, ollama_available, ollama_model, interpret_exception,
    is_exception, reconcile,
)
from comparison import compare_prototypes
from tools import needs_email, parse_csv

DATA = Path(__file__).with_name("data")
TITLE = "Sahakar Bazaar Co-operative Accounts – Supplier Payment Reconciliation Agent"

st.set_page_config(page_title="Sahakar Bazaar Reconciliation", layout="wide")
st.title(TITLE)
st.write("Reconcile supplier payments against invoices and credit notes. Use Ollama to interpret selected exceptions and draft supplier emails.")

llm_enabled = ollama_available()
if not llm_enabled:
    st.info(
        f"Local Ollama model {ollama_model()} is unavailable. Start Ollama and pull the model. "
        "Reconciliation works without Ollama."
    )

use_samples = st.checkbox("Use sample CSV files", value=True)
if use_samples:
    bank, invoices, notes = (DATA / name for name in (
        "bank_statement.csv", "invoices.csv", "credit_notes.csv",
    ))
else:
    bank = st.file_uploader("Upload bank statement CSV", type="csv")
    invoices = st.file_uploader("Upload supplier invoice CSV", type="csv")
    notes = st.file_uploader("Upload credit note CSV", type="csv")

if st.button("Run Reconciliation", type="primary", disabled=not all((bank, invoices, notes))):
    for key in ("run", "interpretation", "email", "exception"):
        st.session_state.pop(key, None)
    try:
        payments = parse_csv(bank, "bank_statement")
        invoice_rows = parse_csv(invoices, "invoices")
        credit_notes = parse_csv(notes, "credit_notes")
        st.session_state.run = reconcile(payments, invoice_rows, credit_notes), credit_notes
    except (ValueError, OSError) as error:
        st.error(f"Could not load the CSVs. {error}")

if "run" in st.session_state:
    results, credit_notes = st.session_state.run
    exceptions = [index for index, row in enumerate(results) if is_exception(row)]
    summary = st.columns(4)
    summary[0].metric("Total payments", len(results))
    summary[1].metric("Matched payments", sum(bool(row["invoice_id"]) for row in results))
    summary[2].metric("Discrepancies", sum(needs_email(row["difference"]) for row in results))
    summary[3].metric("Exceptions", len(exceptions))
    st.caption("Discrepancies include provisional balances awaiting credit verification. Exceptions also include rows that need manual review.")
    # Keep Decimal amounts as exact decimal strings in both the table and export.
    money_columns = ("paid_amount", "invoice_amount", "credit_amount", "difference")
    table = pd.DataFrame(results)
    if results:
        for column in money_columns:
            table[column] = table[column].map(lambda value: "" if value is None else f"{value:.2f}")
    st.dataframe(table, hide_index=True)
    st.download_button(
        "Download reconciliation results as CSV", table.to_csv(index=False),
        file_name="reconciliation_results.csv", mime="text/csv",
    )

    if exceptions:
        st.subheader("Review exceptions")
        index = st.selectbox(
            "Select an exception", exceptions, key="exception",
            format_func=lambda i: f"{results[i]['payment_id']} · {results[i]['supplier_name']}",
        )
        row = results[index]
        st.text(row["remarks"] or "No payment remark.")
        if st.button("Interpret Remarks", disabled=not llm_enabled):
            st.session_state.pop("interpretation", None)
            try:
                st.session_state.interpretation = index, interpret_exception(row, credit_notes)
            except RuntimeError as error:
                st.error(str(error))
        interpretation = st.session_state.get("interpretation")
        if interpretation and interpretation[0] == index:
            explanation, reference, verified_note = interpretation[1]
            st.text(explanation)
            if verified_note:
                st.write(f"Verified {verified_note['credit_note_id']} for Rs. {verified_note['amount']:.2f}. Confirm that the remark authorizes the deduction.")
                if st.button("Apply Verified Credit Note"):
                    apply_verified_note(row, verified_note)
                    st.session_state.pop("interpretation", None)
                    st.session_state.pop("email", None)
                    st.rerun()
            elif reference and not row["credit_note_id"]:
                st.warning("The suggested credit note could not be uniquely verified against a matched invoice.")
        language = st.selectbox("Email language", ["English", "Marathi"])
        can_draft = needs_email(row["difference"]) and not row["credit_review"]
        if st.button("Generate Supplier Email", disabled=not (llm_enabled and can_draft)):
            st.session_state.pop("email", None)
            try:
                st.session_state.email = index, language, draft_supplier_email(row, language)
            except (RuntimeError, ValueError) as error:
                st.error(str(error))
        if not can_draft:
            st.caption("Email drafting requires a matched invoice with a confirmed discrepancy of Rs. 100 or more.")
        draft = st.session_state.get("email")
        if draft and draft[:2] == (index, language):
            st.text(draft[2])

st.subheader("Prototype comparison")
st.caption("Provided assignment benchmarks and projections for 12,000 payments per month at Rs. 60 per million tokens. No live benchmark was run.")
first, hybrid, savings = compare_prototypes()
comparison = pd.DataFrame(
    {"Prototype 1 · LLM does everything": first, "Prototype 2 · Hybrid code and LLM": hybrid}
)
st.table(comparison.astype(str))
st.write(f"Monthly savings with the hybrid prototype are Rs. {savings['cost_savings']:,.0f} and {savings['time_savings']} minutes.")
st.write(
    f"At a 6% exception rate and 4,500 tokens per exception, monthly usage is "
    f"{savings['exception_tokens_millions']} million tokens and costs Rs. {savings['exception_cost']:,.2f}."
)
