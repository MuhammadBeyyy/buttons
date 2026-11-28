"""Quality control: every opportunity is evaluated before publication.

``evaluate`` returns a list of issues and the automatic quality status.
APPROVED / REJECTED are set by people and are never overwritten here.

Status precedence (first match wins):
EXPIRED > NOT ELIGIBLE > DUPLICATE SUSPECTED > INCOMPLETE > REQUIRES VERIFICATION > READY FOR REVIEW
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from mpc_oma.config import ValidationConfig
from mpc_oma.db import Opportunity
from mpc_oma.enums import (
    TARGET_LEVELS,
    DeadlineType,
    Funding,
    Level,
    NigeriaEligibility,
    OpportunityState,
    QualityStatus,
)
from mpc_oma.normalize import is_valid_url, registrable_domain, url_domain

ESSENTIAL_FIELDS = {
    "title": "Opportunity title",
    "who_can_apply": "Who can apply",
    "offers": "What it offers",
    "deadline_text": "Deadline",
    "application_url": "Application link",
}

# severity -> resulting status
_SEVERITY_STATUS = {
    "expired": QualityStatus.EXPIRED,
    "ineligible": QualityStatus.NOT_ELIGIBLE,
    "duplicate": QualityStatus.DUPLICATE_SUSPECTED,
    "incomplete": QualityStatus.INCOMPLETE,
    "verify": QualityStatus.REQUIRES_VERIFICATION,
}
_PRECEDENCE = ["expired", "ineligible", "duplicate", "incomplete", "verify"]


def issue(code: str, severity: str, message: str) -> dict[str, str]:
    return {"code": code, "severity": severity, "message": message}


def opportunity_state(opp: Opportunity, today: date) -> OpportunityState:
    dt = opp.deadline_type
    if dt in (DeadlineType.ONGOING.value, DeadlineType.ROLLING.value) and not opp.deadline:
        return OpportunityState.ONGOING
    if opp.deadline:
        return OpportunityState.CLOSED if opp.deadline < today else OpportunityState.OPEN
    if opp.deadline_note and "opening" in opp.deadline_note.lower():
        return OpportunityState.UPCOMING
    return OpportunityState.UNKNOWN


def evaluate(
    opp: Opportunity, today: date, cfg: ValidationConfig, open_duplicate_count: int = 0
) -> tuple[QualityStatus, list[dict[str, str]], list[str]]:
    issues: list[dict[str, str]] = []
    missing: list[str] = []

    # --- Completeness -----------------------------------------------------
    for attr, label in ESSENTIAL_FIELDS.items():
        val = getattr(opp, attr)
        if attr == "title" and (not val or val.startswith("[Untitled")):
            val = None
        if attr == "deadline_text" and opp.deadline_type in (DeadlineType.ONGOING.value, DeadlineType.ROLLING.value):
            val = val or "ongoing"
        if not val:
            missing.append(label)
    for label in missing:
        issues.append(issue("missing", "incomplete", f"{label} is missing"))
    if not opp.institution_id:
        missing.append("Organizing institution")
        issues.append(issue("missing_institution", "warning", "Organizing institution is missing"))
    if not opp.official_source:
        missing.append("Official source")
        sev = "verify" if cfg.require_official_source else "warning"
        issues.append(issue("missing_source", sev, "Official source is missing"))

    # --- Deadline ---------------------------------------------------------
    dtype = opp.deadline_type
    if opp.deadline and opp.deadline < today and dtype in (DeadlineType.FIXED.value, DeadlineType.AMBIGUOUS.value):
        issues.append(issue("expired", "expired", f"Deadline {opp.deadline.isoformat()} has passed"))
    if dtype == DeadlineType.AMBIGUOUS.value:
        issues.append(issue("ambiguous_deadline", "verify", f"Deadline is ambiguous: {opp.deadline_note or opp.deadline_text}"))
    elif dtype == DeadlineType.UNKNOWN.value and opp.deadline_text:
        issues.append(issue("unclear_deadline", "verify", f"Deadline not established: {opp.deadline_note or opp.deadline_text}"))
    elif dtype in (DeadlineType.ONGOING.value, DeadlineType.ROLLING.value):
        issues.append(issue("ongoing", "info", "Ongoing or rolling. Confirm applications are still open"))

    # --- Eligibility ------------------------------------------------------
    nig = opp.nigeria_eligibility
    if nig == NigeriaEligibility.NOT_ELIGIBLE.name:
        issues.append(issue("not_nigeria", "ineligible", opp.nigeria_basis or "Not open to Nigerians"))
    elif nig == NigeriaEligibility.LIKELY.name:
        issues.append(issue("nigeria_unconfirmed", "verify", "Nigerian eligibility is implied but not stated. Confirm"))
    elif nig == NigeriaEligibility.UNKNOWN.name:
        issues.append(issue("nigeria_unknown", "verify", "Nigerian eligibility could not be established"))

    levels = set(opp.eligible_levels or [])
    target_hit = {Level[x] for x in levels if x in Level.__members__} & TARGET_LEVELS
    if levels and not target_hit:
        issues.append(issue("level_mismatch", "ineligible",
                            f"Not aimed at SS3 / awaiting-admission / 100L / 200L ({opp.levels_basis or 'other applicants'})"))
    elif not levels:
        issues.append(issue("level_unknown", "verify", "Eligible educational level could not be established"))
    elif Level.OTHER.name in levels:
        issues.append(issue("level_mixed", "info", "Also mentions other applicant groups. Check level wording"))
    for r in opp.restrictions or []:
        if r.startswith(("Restricted to students of", "Restricted to indigenes", "Restricted to")):
            issues.append(issue("restriction", "verify", r))
        elif r.startswith("Age limit"):
            lo, _, hi = r.removeprefix("Age limit: ").partition("-")
            if (hi and hi.isdigit() and int(hi) < 15) or (lo and lo.isdigit() and int(lo) > 25):
                issues.append(issue("age_mismatch", "ineligible", f"{r} does not fit the target audience"))
            else:
                issues.append(issue("age_limit", "info", r))
        else:
            issues.append(issue("restriction_info", "info", r))

    # --- Funding ----------------------------------------------------------
    if opp.funding == Funding.UNKNOWN.name:
        issues.append(issue("funding_unknown", "warning", "Cost/funding is not stated (not assumed to be free)"))

    # --- Links ------------------------------------------------------------
    for attr, label in (("application_url", "Application link"), ("official_source", "Official source")):
        url = getattr(opp, attr)
        if not url:
            continue
        if not is_valid_url(url):
            issues.append(issue("malformed_url", "verify", f"{label} looks malformed: {url}"))
            continue
        dom = url_domain(url) or ""
        if any(dom == d or dom.endswith("." + d) for d in cfg.shortener_domains):
            issues.append(issue("short_url", "verify", f"{label} is a shortened link ({dom}). Replace with the full official URL"))
        if any(dom == d or dom.endswith("." + d) for d in cfg.aggregator_domains):
            issues.append(issue("aggregator_url", "verify", f"{label} points to a third-party listing site ({dom}), not the organiser"))
        if url.lower().startswith("http://"):
            issues.append(issue("insecure_url", "warning", f"{label} uses http:// (not https)"))
    if opp.application_url and not opp.application_url_labelled:
        issues.append(issue("unlabelled_link", "verify", "Application link was taken from unlabelled text. Confirm it is the direct application page"))
    if opp.application_url and opp.official_source:
        a, b = registrable_domain(opp.application_url), registrable_domain(opp.official_source)
        generic = {"google.com", "forms.gle", "typeform.com", "airtable.com", "microsoft.com", "jotform.com", "smapply.io",
                   "submittable.com", "linkedin.com", "eventbrite.com", "zoom.us", "coursera.org", "edx.org"}
        if a and b and a != b and a not in generic:
            issues.append(issue("domain_mismatch", "info", f"Application link ({a}) and official source ({b}) are on different domains"))

    # --- Category / writing -------------------------------------------------
    if (opp.category_confidence or 0) < 0.15 and not opp.category_overridden:
        issues.append(issue("category_uncertain", "verify", "Category suggestion is uncertain. Confirm the category"))
    if not opp.why_worth_exploring:
        issues.append(issue("why_missing", "verify", "Not enough information to write 'Why It Is Worth Exploring'. Add it manually"))

    # --- Duplicates -------------------------------------------------------
    if open_duplicate_count:
        issues.append(issue("duplicate", "duplicate", f"{open_duplicate_count} unresolved duplicate flag(s). Run 'oma duplicates'"))

    status = QualityStatus.READY_FOR_REVIEW
    severities = {i["severity"] for i in issues}
    for sev in _PRECEDENCE:
        if sev in severities:
            status = _SEVERITY_STATUS[sev]
            break
    return status, issues, missing


def approval_blockers(opp: Opportunity) -> list[str]:
    """Problems that require --force to approve."""
    blockers = []
    for i in opp.quality_issues or []:
        if i["severity"] in ("expired", "ineligible", "incomplete", "duplicate"):
            blockers.append(i["message"])
    return blockers


def status_counts_label(status: Optional[str]) -> str:
    return status or "-"
