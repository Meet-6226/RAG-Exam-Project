# Sahakar Bazaar Co-operative Accounts – Supplier Payment Reconciliation Agent

**Subject** · LLMs, RAG & Agentic AI · B.Tech CSE

Sahakar Bazaar’s accounts team needs to connect each bank payment to a supplier invoice and explain any remaining balance. Bank references come in different formats, suppliers sometimes deduct credit notes for returned stock, and handwritten-style remarks can be hard to interpret.

The project aims to match payments consistently, calculate exact rupee differences, flag uncertain records, and use Ollama for language work on individual exceptions. The app is a local Streamlit demo.

## 148.1 — Classify the work

| Task | Responsibility | Component | Reason |
| --- | --- | --- | --- |
| T1 | Read CSVs and normalize references | Python with Pandas | Input columns, formats and cleaning rules are explicit. |
| T2 | Match payments to invoices | Python with RapidFuzz | Exact lookup and fuzzy scores are repeatable. Close candidates go to manual review. |
| T3 | Verify credit notes, calculate balances and apply tolerance | Python with Decimal | Ledger records supply the values and business rules determine the result. |
| T4 | Interpret a remark and extract a possible credit note ID | Ollama with Python verification | The wording varies. The ledger determines whether the suggestion is usable. |
| T5 | Explain unusual cases and suggest a manual next step | Ollama | Missing references and informal remarks benefit from a short explanation. |
| T6 | Draft a discrepancy email in English or Marathi | Ollama with Python-supplied facts | Ollama drafts the prose. Python inserts the verified supplier, invoice, amounts and discrepancy direction. |

The stack is Python, Streamlit, Pandas, RapidFuzz, local Ollama, python-dotenv and Pytest. The three CSVs are the source records.

## 148.2 — General principle and counter-example

Use code when inputs and rules can produce a repeatable answer. Use an LLM when a task depends on interpreting or producing language. Verify any extracted reference against a source record before it affects the balance.

For example, Rs. 53,100 invoiced and Rs. 52,300 paid yield a difference of Rs. 800. A model that guesses an Rs. 800 credit based on a returns remark could incorrectly mark the invoice balanced. For PAY006, the bank remark explicitly identifies CN-44, and the credit-note CSV verifies that note and amount for Sahyadri Foods and INV1301. PAY005 has the same billed and paid amounts with no credit deduction, so its Rs. 800 short payment requires action.

## 148.3 — Compare the prototypes

These are **provided assignment benchmark figures**, with projections derived from them. The app displays the same calculations.

| Measure | Prototype 1 · LLM does everything | Prototype 2 · Hybrid code and LLM |
| --- | ---: | ---: |
| Correct matches per 1,000 | 912 | 991 |
| Match error rate | (1,000 − 912) / 1,000 = 8.8% | (1,000 − 991) / 1,000 = 0.9% |
| Arithmetic errors per 1,000 | 37 | 0 |
| Arithmetic error rate | 37 / 1,000 = 3.7% | 0 / 1,000 = 0% |
| Remarks accuracy | 83% | 85% |
| Tokens per 1,000 payments | 2.6 million | 0.35 million |
| Runtime per 1,000 payments | 41 min | 6 min |
| Monthly tokens | 2.6 × 12 = 31.2 million | 0.35 × 12 = 4.2 million |
| Monthly cost at Rs. 60 per million | 31.2 × 60 = Rs. 1,872 | 4.2 × 60 = Rs. 252 |
| Monthly runtime | 41 × 12 = 492 min | 6 × 12 = 72 min |

At 12,000 payments per month, the hybrid prototype saves **Rs. 1,620** and **420 minutes (7 hours)**. The separate exception-only estimate uses 12,000 × 6% = 720 exceptions. At 4,500 tokens each, that is **3.24 million tokens** and **Rs. 194.40** per month.

## 148.4 — Build the agent and tools

```text
Bank, invoice and credit-note CSVs
    → Pandas parsing → normalized matching → verified credits → Decimal balances
    → Streamlit summary, results table and CSV download
    → Selected exception → Ollama interpretation → ledger lookup → user confirmation
    → Confirmed discrepancy → Ollama email prose + verified facts from Python
```

| Tool | Role |
| --- | --- |
| `parse_csv()` | Checks required columns, keeps identifiers as strings and parses amounts as Decimal. |
| `normalize_reference()` | Uppercases, removes separators and strips leading zeros from numeric segments. |
| `match_payments()` | Tries exact matching within the same supplier, then compares reference similarity. |
| `lookup_credit_note()` | Requires a unique credit note with the same normalized reference, supplier and invoice. |
| `compute_difference()` | Calculates invoice amount − payment amount − verified credit. |
| `needs_email()` | Checks whether the absolute difference is at least Rs. 100. |

`INV981`, `inv-981` and `INV-000981` normalize to `INV981`. A fuzzy match requires a RapidFuzz ratio of at least 85 and a lead of more than five points. Exact duplicates and close fuzzy candidates go to manual review. The demo expects one payment per invoice. If multiple payments resolve to the same invoice, the affected payments go to manual review.

The sign of the difference distinguishes short payments (positive) from overpayments (negative). A zero difference is balanced, and a nonzero absolute difference below Rs. 100 is within tolerance. Unverified credit claims are flagged for review, and email drafting waits for a confirmed discrepancy.

`agent.py` runs reconciliation locally. It handles the explicit `adj against CN 44 returns` pattern by checking the ledger. For other remarks, the user can send one exception to Ollama. Python checks that a proposed note appears in the remark and verifies it against the local ledger. The user confirms applicability before Python recalculates the balance. The app requests email prose only when asked and inserts the actual figures locally. The app displays drafts for review.

## 148.5 — Run and evaluate

From the project directory:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1` and use `python -m venv .venv` if `python3` is unavailable.

To enable language features, start Ollama and make the default model available locally. Run `ollama serve` in a separate terminal if the Ollama desktop app or service is stopped.

```sh
ollama pull llama3.2:latest
```

If the model is already installed, you can launch Streamlit right away. To choose another installed chat model, copy `.env.example` to `.env`, set `OLLAMA_MODEL` to its name from `ollama list`, and restart Streamlit. Requests go to Ollama on `127.0.0.1:11434`. The sample reconciliation, comparison and CSV download work with Ollama stopped. [Ollama chat API documentation](https://docs.ollama.com/api/chat)

1. Select **Use sample CSV files** and click **Run Reconciliation**. For your own data, clear the checkbox and upload CSVs with the same headers as the files in `data/`.
2. Compare PAY005 and PAY006 to demonstrate the effect of a verified credit note. Review PAY009 for ambiguity and PAY010 for an unmatched payment.
3. With Ollama enabled, interpret the remark on PAY012. Review the suggestion and apply CN-51 if you confirm it belongs to the transfer. Select PAY005 or PAY008 to draft a discrepancy email.
4. Download the results as CSV and review the provided benchmark comparison.

Run the deterministic tests with:

```sh
python -m pytest -q
```

The tests cover CSV handling, normalization, matching, ambiguities, missing matches, credit-note verification, Decimal calculations, the tolerance boundary and the supplied projections. `tests/llm_evaluation.json` provides expected remark interpretations and email review criteria. Compare actual Ollama outputs against that rubric with your installed model. Live LLM evaluation is pending.

### Conclusion

Python owns matching, verification and every balance calculation. Ollama interprets selected remarks and drafts correspondence. This division makes the balances traceable to the uploaded records and keeps model requests limited to cases where language judgment is needed.
