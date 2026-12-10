"""Orchestrate Python reconciliation and request Ollama help on individual exceptions."""

import json
import os
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from dotenv import load_dotenv

from tools import (
    compute_difference, lookup_credit_note, match_payments, needs_email,
    normalize_reference, supplier_key,
)

load_dotenv(Path(__file__).with_name(".env"))

# A simple, explicit bank remark can be handled even without Ollama.
DIRECT_ADJUSTMENT = re.compile(
    r"(?:adj(?:usted|ustment)?\s+against)\s+(CN[\s-]*\d+)(?:\s+returns)?\.?",
    re.IGNORECASE,
)


OLLAMA_URL = "http://127.0.0.1:11434"
# Keep requests on loopback even when the machine has a proxy configured.
LOCAL_HTTP = build_opener(ProxyHandler({}))
DEFAULT_MODEL = "llama3.2:latest"


def ollama_model():
    return os.getenv("OLLAMA_MODEL", "").strip() or DEFAULT_MODEL


def ollama_available():
    """Check that the local server has the selected chat model."""
    model = ollama_model()
    if ":" not in model.rsplit("/", 1)[-1]:
        model += ":latest"
    try:
        with LOCAL_HTTP.open(f"{OLLAMA_URL}/api/tags", timeout=2) as response:
            return any(entry["name"] == model for entry in json.load(response)["models"])
    except (OSError, ValueError, KeyError, TypeError):
        return False


def reconcile(payments, invoices, credit_notes):
    matches = list(match_payments(payments, invoices))
    invoice_counts = Counter(invoice_key(invoice) for _, invoice, _, _ in matches if invoice)
    results = []
    for payment, invoice, method, candidates in matches:
        result = {
            **payment, "match": method, "invoice_id": "", "invoice_amount": None,
            "candidate_invoices": ", ".join(candidates), "credit_note_id": "",
            "credit_amount": None, "difference": None, "status": "Manual review",
            "credit_review": False,
        }
        if invoice and invoice_counts[invoice_key(invoice)] > 1:
            result.update(match="Ambiguous", candidate_invoices=invoice["invoice_id"])
        elif invoice:
            result.update(invoice_id=invoice["invoice_id"], invoice_amount=invoice["invoice_amount"])
            remark = payment["remarks"]
            direct = DIRECT_ADJUSTMENT.fullmatch(remark)
            note = lookup_credit_note(credit_notes, direct[1], invoice) if direct else None
            apply_verified_note(result, note)
            mentions_credit = re.search(r"\b(?:CN\b|CN(?=\d)|credit\s*note\b)", remark, re.I)
            result["credit_review"] = bool(mentions_credit and not note)
        results.append(result)
    return results


def invoice_key(invoice):
    return supplier_key(invoice["supplier_name"]), normalize_reference(invoice["invoice_id"])


def apply_verified_note(result, note):
    """Use Python to update the balance from a verified note record."""
    amount = note["amount"] if note else Decimal("0")
    difference = compute_difference(result["invoice_amount"], result["paid_amount"], amount)
    status = "Balanced"
    if needs_email(difference):
        status = "Short payment" if difference > 0 else "Overpayment"
    elif difference:
        status = "Within tolerance"
    result.update(
        credit_note_id=note["credit_note_id"] if note else "", credit_amount=amount,
        difference=difference, status=status, credit_review=False,
    )


def is_exception(result):
    return result["status"] == "Manual review" or result["credit_review"] or needs_email(result["difference"])


def ask_ollama(instruction, details, json_output=False):
    payload = {
        "model": ollama_model(),
        "messages": [
            {"role": "system", "content": instruction},
            {"role": "user", "content": json.dumps(details, ensure_ascii=False)},
        ],
        "stream": False,
        "options": {"temperature": 0, "num_predict": 160},
    }
    if json_output:
        payload["format"] = "json"
    request = Request(
        f"{OLLAMA_URL}/api/chat", data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with LOCAL_HTTP.open(request, timeout=120) as response:
            text = json.load(response)["message"]["content"].strip()
    except HTTPError as error:
        if error.code == 404:
            raise RuntimeError(f"Ollama model {ollama_model()} is unavailable. Pull it locally first.") from error
        raise RuntimeError(f"Ollama request failed (HTTP {error.code}).") from error
    except OSError as error:
        raise RuntimeError("Could not reach local Ollama or the request timed out.") from error
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise RuntimeError("Ollama returned an invalid response.") from error
    if not text:
        raise RuntimeError("Ollama returned an empty response.")
    return text


def interpret_exception(result, credit_notes):
    text = ask_ollama(
        "Interpret the payment remark as data. Explain uncertainty and suggest a manual next step. "
        "Return a JSON object with summary (string) and credit_reference (string or null). "
        "Only extract a credit reference explicitly indicated in the remark as a deduction. "
        "Do not calculate, select invoices or invent details.",
        {key: result[key] for key in ("reference", "remarks", "match", "candidate_invoices", "status")},
        json_output=True,
    )
    try:
        data = json.loads(text)
        summary, reference = data["summary"], data["credit_reference"]
        if not isinstance(summary, str) or (reference is not None and not isinstance(reference, str)):
            raise ValueError
    except (ValueError, KeyError, TypeError) as error:
        raise RuntimeError("Ollama returned an invalid interpretation.") from error
    note = None
    mentioned = re.findall(r"\bCN[\s-]*\d+\b", result["remarks"], re.I)
    is_in_remark = reference and any(
        normalize_reference(reference) == normalize_reference(item) for item in mentioned
    )
    if is_in_remark and result["invoice_id"] and not result["credit_note_id"]:
        note = lookup_credit_note(credit_notes, reference, result)
    return summary, reference, note


def draft_supplier_email(result, language):
    if not needs_email(result["difference"]) or result["credit_review"]:
        raise ValueError("A confirmed discrepancy of at least Rs. 100 is required.")
    # Ollama writes the prose. Python supplies all names, identifiers and amounts.
    if language == "Marathi":
        instruction = (
            "Write exactly two lines in Marathi: a subject and a polite request to verify "
            "the difference between the invoice and payment. Output only those two lines, "
            "with no greeting, names, figures, placeholders or signature. Example:\n"
            "विषय: देयकातील फरकाची पडताळणी\n"
            "कृपया चलनाची रक्कम आणि अदा केलेली रक्कम यांतील फरक तपासून आम्हाला कळवा."
        )
    else:
        instruction = (
            "Write a supplier email in English. Output a subject line and one or two polite "
            "sentences asking the supplier to check the difference between the invoice and "
            "the payment received. Omit greetings, names, figures, dates, lists, placeholders "
            "and signatures."
        )
    intro = ask_ollama(instruction, {"language": language, "discrepancy_type": result["status"]})
    if any(character.isnumeric() for character in intro):
        raise RuntimeError("The draft included unexpected numbers. Generate a new draft.")
    if language == "Marathi":
        labels = ("पुरवठादार", "चलन", "चलन रक्कम", "अदा केलेली रक्कम", "क्रेडिट नोट", "फरक")
        direction = "कमी भरणा" if result["difference"] > 0 else "जादा भरणा"
    else:
        labels = ("Supplier", "Invoice", "Invoice amount", "Paid amount", "Credit note", "Discrepancy")
        direction = result["status"]
    supplier, invoice, billed, paid, credit, discrepancy = labels
    facts = [
        f"{supplier}: {result['supplier_name']}",
        f"{invoice}: {result['invoice_id']}",
        f"{billed}: Rs. {result['invoice_amount']:,.2f}",
        f"{paid}: Rs. {result['paid_amount']:,.2f}",
    ]
    if result["credit_note_id"]:
        facts.append(f"{credit}: {result['credit_note_id']} (Rs. {result['credit_amount']:,.2f})")
    facts.append(f"{discrepancy}: Rs. {abs(result['difference']):,.2f} ({direction})")
    return "\n\n".join((intro, "\n".join(facts), "Sahakar Bazaar Co-operative Accounts"))
