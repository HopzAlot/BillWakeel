
"""Independent safety checks for bill findings and bill checkability (SCRUM-44)."""

from __future__ import annotations

import math
import re
from datetime import datetime
from urllib.parse import urlparse

from models.bill import BillExtraction
from models.finding import FindingsResponse
from services.bill_to_tariff import normalize_disco
from services.charge_names import charge_component_key
from services.tariff_engine import TariffEngineError
from services.tariff_retrieval import _get_index, _resolve_disco_dir


# Low-confidence findings are not safe enough to display.
MIN_CONFIDENCE = {
    "high": 3,
    "medium": 2,
    "low": 1,
}
MIN_FINDING_CONFIDENCE = MIN_CONFIDENCE["medium"]

TOLERANCE_PKR = 1.0

_ACCUSATORY_TERMS = re.compile(
    r"\b(fraud|cheat|steal|illegal|scam)\b",
    re.IGNORECASE,
)

_NEUTRAL_EXPLANATION = (
    "This charge differs from the amount calculated using the available "
    "tariff evidence. Please review the cited source and bill details."
)

_SUPPORTED_PROVIDERS = {
    "k-electric": "k-electric",
    "k electric": "k-electric",
    "ke": "k-electric",
    "karachi electric": "k-electric",
    "iesco": "iesco",
    "islamabad electric supply": "iesco",
    "lesco": "lesco",
    "lahore electric supply": "lesco",
}

_ENGINE_DISCO_DIRS = {
    "K-Electric": "k-electric",
    "IESCO": "iesco",
    "LESCO": "lesco",
}

_DISCO_CODES = {
    "k-electric": "KE",
    "iesco": "IESCO",
    "lesco": "LESCO",
}


def _may_be_negative(charge_name: str) -> bool:
    """Only the quarterly adjustment can legitimately be a credit (K-Electric's
    is currently negative). Recognised by the same name rules the comparison uses,
    so "Uniform Quarterly Adjustment" counts, not only names containing "QTA"."""
    parts = [part.strip() for part in charge_name.split(" + ")]
    return any(
        "qta" in part.lower() or charge_component_key(part) == "qta" for part in parts
    )


def _is_finite_number(value) -> bool:
    """Check that a value is a finite number."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _normalise_provider(provider: str | None) -> str | None:
    """Return the supported DISCO directory name for an exact provider alias."""
    if not provider:
        return None

    value = provider.strip().lower()
    exact = _SUPPORTED_PROVIDERS.get(value)
    if exact is not None:
        return exact

    # The model reads the provider as printed, often the full company name
    # ("Islamabad Electric Supply Company"). Use the same matcher as the tariff
    # engine so the guardrails and the engine can never disagree about which
    # company a bill is from.
    try:
        return _ENGINE_DISCO_DIRS.get(normalize_disco(provider))
    except TariffEngineError:
        return None


def _valid_http_url(url: str | None) -> bool:
    """Accept only complete HTTP or HTTPS URLs."""
    if not isinstance(url, str) or not url or url != url.strip():
        return False

    try:
        parsed = urlparse(url)
        return (
            parsed.scheme.lower() in {"http", "https"}
            and bool(parsed.netloc)
            and not parsed.username
            and not parsed.password
        )
    except ValueError:
        return False


def _same_url(first: str, second: str) -> bool:
    """Compare source URLs while ignoring a trailing slash."""
    return first.rstrip("/") == second.rstrip("/")


def _valid_month(month: str | None) -> bool:
    """Check YYYY-MM billing month format."""
    return bool(
        month
        and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month)
    )


def _chunk_covers_month(chunk, billing_month: str) -> bool:
    """Safely check whether a tariff chunk covers the billing month."""
    start = chunk.effective_from_month
    end = chunk.effective_to_month

    if start and billing_month < start:
        return False

    if end and billing_month > end:
        return False

    return True


def _latest_adjustment_month(index) -> str | None:
    """Find the latest recorded QTA/quarterly-adjustment coverage month."""
    months = []

    for chunk in index.chunks:
        description = " ".join(
            str(value or "")
            for value in (
                chunk.clause_id,
                chunk.heading,
                chunk.text,
            )
        ).lower()

        if "qta" in description or "quarterly adjustment" in description:
            if chunk.effective_to_month:
                months.append(chunk.effective_to_month)

    return max(months) if months else None


def check_bill(
    extraction: BillExtraction,
) -> tuple[bool, list[str], list[str]]:
    """
    Check whether an extracted bill contains enough information
    for tariff checking.

    Returns:
        (can_check, reasons, warnings)
    """
    reasons: list[str] = []
    warnings: list[str] = []

    provider_directory = _normalise_provider(extraction.provider)

    if extraction.utility != "electricity":
        reasons.append(
            "Only electricity bills can currently be checked."
        )

    if provider_directory is None:
        reasons.append(
            "The electricity provider is missing or unsupported."
        )

    if not _valid_month(extraction.billing_month):
        reasons.append(
            "The billing month is missing or invalid."
        )

    if not extraction.tariff_category:
        reasons.append(
            "The tariff category is missing."
        )

    if (
        not _is_finite_number(extraction.sanctioned_load_kw)
        or extraction.sanctioned_load_kw <= 0
    ):
        reasons.append(
            "The sanctioned load is missing or invalid."
        )

    if (
        not _is_finite_number(extraction.units_consumed)
        or extraction.units_consumed < 0
    ):
        reasons.append(
            "Units consumed are missing or invalid."
        )

    if not extraction.charges:
        reasons.append(
            "No charge lines could be read from the bill."
        )
    else:
        invalid_charge = any(
            not _is_finite_number(line.amount_pkr)
            for line in extraction.charges
        )

        if invalid_charge:
            reasons.append(
                "One or more extracted charge amounts are invalid."
            )

    if getattr(extraction, "document_incomplete", False):
        reasons.append(
            "The bill document appears incomplete or cropped."
        )
    # Reject bills older than the available tariff coverage.
    if provider_directory and _valid_month(extraction.billing_month):
        try:
            disco_dir = _resolve_disco_dir(provider_directory)
            index = _get_index(disco_dir)

            coverage_starts = [
                chunk.effective_from_month
                for chunk in index.chunks
                if chunk.effective_from_month
            ]

            if coverage_starts:
                earliest_month = min(coverage_starts)

                if extraction.billing_month < earliest_month:
                    earliest_label = datetime.strptime(
                        earliest_month, "%Y-%m"
                    ).strftime("%B %Y")

                    reasons.append(
                        "This bill is older than the available tariff data. "
                        f"Tariff coverage starts in {earliest_label}."
                    )

        except (ValueError, FileNotFoundError):
            warnings.append(
                "The tariff corpus could not be checked for its "
                "earliest coverage period."
            )

    # Compare extracted current charges with the printed bill total.
    # Arrears are excluded because they are not current-period charges.
    total = extraction.total_payable_by_due_date
    arrears = extraction.arrears_pkr or 0.0

    if not reasons and extraction.charges and total is not None:
        if (
            all(_is_finite_number(line.amount_pkr)
                for line in extraction.charges)
            and _is_finite_number(total)
            and _is_finite_number(arrears)
        ):
            charges_total = sum(
                line.amount_pkr for line in extraction.charges
            )

            expected_current_total = total - arrears

            if abs(charges_total - expected_current_total) > TOLERANCE_PKR:
                warnings.append(
                    "The extracted charge lines do not reconcile with the "
                    "printed bill total; some charge lines may be missing."
                )
        else:
            warnings.append(
                "The charge lines or printed bill total contain invalid "
                "numeric values, so reconciliation could not be completed."
            )

    # Check whether the bill is later than the latest recorded
    # quarterly adjustment in the provider's tariff corpus.
    if provider_directory and _valid_month(extraction.billing_month):
        try:
            disco_dir = _resolve_disco_dir(provider_directory)
            index = _get_index(disco_dir)
            latest_month = _latest_adjustment_month(index)

            if (
                latest_month
                and extraction.billing_month > latest_month
            ):
                latest_label = datetime.strptime(
                    latest_month, "%Y-%m"
                ).strftime("%B %Y")

                warnings.append(
                    "This bill is later than the latest quarterly "
                    f"adjustment recorded ({latest_label}). "
                    "Some adjustments may be unavailable."
                )

        except (ValueError, FileNotFoundError):
            warnings.append(
                "The tariff corpus could not be checked for the "
                "latest quarterly adjustment."
            )

    return not reasons, reasons, warnings


def verify_findings(
    response: FindingsResponse,
    disco: str,
    billing_month: str | None,
    trusted_urls: set[str] | None = None,
) -> FindingsResponse:
    """
    Independently verify findings against the provider's tariff corpus.

    Args:
        response: Generated findings to verify.
        disco: Provider/DISCO name.
        billing_month: Bill's billing month in YYYY-MM format.
        trusted_urls: Optional set of URLs trusted by the pipeline.
            When supplied, every finding URL must belong to this set.

    Returns:
        FindingsResponse containing only accepted findings.
        Rejected findings are removed and each removal adds a warning.
    """
    warnings = list(response.warnings)

    # A missing or invalid month cannot safely verify time-dependent clauses.
    if not _valid_month(billing_month):
        for _ in response.findings:
            warnings.append(
                "Findings were withheld because the billing month "
                "is missing or invalid."
            )

        return response.model_copy(
            update={"findings": [], "warnings": warnings}
        )

    try:
        disco_dir = _resolve_disco_dir(disco)
        index = _get_index(disco_dir)
        expected_disco_code = _DISCO_CODES[disco_dir]
    except (ValueError, FileNotFoundError, KeyError):
        return response.model_copy(
            update={
                "findings": [],
                "warnings": [
                    *warnings,
                    "Findings were withheld because the provider's "
                    "tariff corpus could not be verified.",
                ],
            }
        )

    verified = []
    seen: set[tuple[str, str]] = set()

    for finding in response.findings:
        reason: str | None = None

        # 1. Confidence check.
        if (
            MIN_CONFIDENCE.get(finding.confidence, 0)
            < MIN_FINDING_CONFIDENCE
        ):
            reason = (
                "Finding withheld because its confidence is too low."
            )

        # 2. Numeric and arithmetic checks.
        elif not all(
            _is_finite_number(value)
            for value in (
                finding.billed_amount_pkr,
                finding.expected_amount_pkr,
                finding.difference_pkr,
            )
        ):
            reason = (
                "Finding withheld because its monetary values are invalid."
            )

        elif (
            finding.expected_amount_pkr < 0
            and not _may_be_negative(finding.charge_name)
        ):
            reason = (
                "Finding withheld because its expected amount is invalid."
            )

        elif abs(
            finding.difference_pkr
            - (
                finding.billed_amount_pkr
                - finding.expected_amount_pkr
            )
        ) > TOLERANCE_PKR:
            reason = (
                "Finding withheld because its arithmetic is inconsistent."
            )

        elif abs(finding.difference_pkr) <= TOLERANCE_PKR:
            reason = (
                "Finding withheld because its difference is within "
                "rounding tolerance."
            )

        # 3. Replace accusatory wording with neutral wording.
        if reason is None and _ACCUSATORY_TERMS.search(
            finding.explanation
        ):
            finding = finding.model_copy(
                update={"explanation": _NEUTRAL_EXPLANATION}
            )

        # 4. Exact clause ID and text must exist in this provider's index.
        matching = []

        if reason is None:
            matching = [
                chunk
                for chunk in index.chunks
                if (
                    chunk.disco == expected_disco_code
                    and chunk.clause_id == finding.clause_id
                    and chunk.text == finding.clause_text
                )
            ]

            if not matching:
                reason = (
                    "Finding withheld because its clause ID and exact "
                    "text could not be verified in this provider's "
                    "tariff corpus."
                )

        # 5. Billing-month coverage.
        if reason is None:
            chunk = matching[0]

            if not _chunk_covers_month(chunk, billing_month):
                reason = (
                    "Finding withheld because its tariff clause does "
                    "not cover this billing month."
                )

        # 6. Source URL validation.
        if reason is None:
            if not _valid_http_url(finding.source_url):
                reason = (
                    "Finding withheld because its source link is missing "
                    "or invalid."
                )

            # If the clause has its own source URL, it must match exactly.
            elif chunk.source_url and not _same_url(
                finding.source_url,
                chunk.source_url,
            ):
                reason = (
                    "Finding withheld because its source link "
                    "does not match the tariff clause."
                )

            # If the pipeline supplies trusted URLs, the finding's URL
            # must belong to that set.
            elif trusted_urls is not None and not any(
                _valid_http_url(url)
                and _same_url(finding.source_url, url)
                for url in trusted_urls
            ):
                reason = (
                    "Finding withheld because its source link is not "
                    "in the trusted source URL set."
                )

        # 7. Duplicate check.
        key = (
            finding.clause_id,
            finding.charge_name.strip().lower(),
        )

        if reason is None and key in seen:
            reason = "Duplicate finding withheld."

        if reason is not None:
            warnings.append(reason)
        else:
            seen.add(key)
            verified.append(finding)

    return response.model_copy(
        update={
            "findings": verified,
            "warnings": warnings,
        }
    )
