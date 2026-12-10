"""Calculate projections from the supplied assignment benchmarks."""

from decimal import Decimal

MONTHLY_PAYMENTS = 12000
RUPEES_PER_MILLION = 60


def project(correct, arithmetic_errors, remarks_accuracy, tokens_millions, minutes):
    batches = MONTHLY_PAYMENTS // 1000
    monthly_tokens = Decimal(tokens_millions) * batches
    return {
        "Correct matches per 1,000": correct,
        "Arithmetic errors per 1,000": arithmetic_errors,
        "Match error rate": f"{(1000 - correct) / 10:g}%",
        "Arithmetic error rate": f"{arithmetic_errors / 10:g}%",
        "Remarks accuracy": f"{remarks_accuracy}%",
        "Tokens per 1,000 (millions)": Decimal(tokens_millions),
        "Runtime per 1,000 (minutes)": minutes,
        "Monthly tokens (millions)": monthly_tokens,
        "Monthly cost (Rs.)": monthly_tokens * RUPEES_PER_MILLION,
        "Monthly runtime (minutes)": minutes * batches,
    }


def compare_prototypes():
    first = project(912, 37, 83, "2.6", 41)
    hybrid = project(991, 0, 85, "0.35", 6)
    exception_tokens = int(MONTHLY_PAYMENTS * Decimal("0.06")) * 4500
    return first, hybrid, {
        "cost_savings": first["Monthly cost (Rs.)"] - hybrid["Monthly cost (Rs.)"],
        "time_savings": first["Monthly runtime (minutes)"] - hybrid["Monthly runtime (minutes)"],
        "exception_tokens_millions": Decimal(exception_tokens) / 1_000_000,
        "exception_cost": Decimal(exception_tokens) / 1_000_000 * RUPEES_PER_MILLION,
    }
