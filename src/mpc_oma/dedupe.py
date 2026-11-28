"""Duplicate detection and application-cycle tracking.

A new candidate is compared with every stored opportunity using the
normalised title, organising institution, application / source URLs,
deadline, cycle markers (years, cohort numbers) and RapidFuzz similarity.

* EXACT    – same normalised title, compatible institution / link / deadline
             / cycle. Consolidated automatically (no new record).
* LIKELY   – very probably the same opportunity but something differs
             (word order, a changed link, a moved deadline). Flagged.
* POSSIBLE – related (same organiser, similar title). Flagged.
* NEW CYCLE – same programme, but a different year/cohort or a deadline far
             from the earlier one. Stored as a new record linked to the
             previous cycle; never merged.

Records are never merged merely because their titles look alike.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Iterable, Optional

from rapidfuzz import fuzz

from mpc_oma.config import DuplicateConfig
from mpc_oma.db import Opportunity
from mpc_oma.enums import DuplicateClass
from mpc_oma.normalize import cycle_markers, normalize_institution, normalize_title, url_key


@dataclass
class Candidate:
    title: str
    institution: Optional[str]
    application_url: Optional[str]
    official_source: Optional[str]
    deadline: Optional[date]
    cycle_label: Optional[str] = None

    @property
    def norm_title(self) -> str:
        return normalize_title(self.title)

    @property
    def norm_inst(self) -> str:
        return normalize_institution(self.institution)

    @property
    def markers(self) -> set[str]:
        return {m for m in cycle_markers(self.title, self.cycle_label)}


@dataclass
class Match:
    other_id: int
    kind: str  # "exact" | "new_cycle" | "likely" | "possible" | "older_cycle"
    score: float
    reasons: list[str] = field(default_factory=list)

    @property
    def classification(self) -> Optional[DuplicateClass]:
        return {
            "exact": DuplicateClass.EXACT,
            "likely": DuplicateClass.LIKELY,
            "possible": DuplicateClass.POSSIBLE,
            "older_cycle": DuplicateClass.POSSIBLE,
        }.get(self.kind)


def candidate_from_opportunity(o: Opportunity) -> Candidate:
    return Candidate(
        title=o.title,
        institution=o.institution.name if o.institution else None,
        application_url=o.application_url,
        official_source=o.official_source,
        deadline=o.deadline,
        cycle_label=o.cycle_label,
    )


def _year_of(markers: set[str]) -> Optional[int]:
    years = [int(m[:4]) for m in markers if m[:4].isdigit()]
    return max(years) if years else None


def compare(c: Candidate, e: Candidate, e_id: int, cfg: DuplicateConfig) -> Optional[Match]:
    nt_c, nt_e = c.norm_title, e.norm_title
    if not nt_c or not nt_e:
        return None
    t_sort = fuzz.token_sort_ratio(nt_c, nt_e)
    t_set = fuzz.token_set_ratio(nt_c, nt_e)
    score = max(float(t_sort), t_set * 0.95)

    ic, ie = c.norm_inst, e.norm_inst
    inst_same = bool(ic and ie and (ic == ie or fuzz.token_set_ratio(ic, ie) >= 90))
    inst_compat = not ic or not ie or inst_same
    ac, ae = url_key(c.application_url), url_key(e.application_url)
    sc, se = url_key(c.official_source), url_key(e.official_source)
    app_same = bool(ac and ae and ac == ae)
    src_same = bool(sc and se and sc == se)
    url_conflict = bool(ac and ae and ac != ae)
    dl_conflict = bool(c.deadline and e.deadline and c.deadline != e.deadline)
    mc, me = c.markers, e.markers
    cycle_conflict = bool(mc and me and mc.isdisjoint(me))

    same_title = nt_c == nt_e
    identity = same_title or (app_same and t_sort >= 80) or (t_sort >= cfg.likely_threshold and inst_same)
    reasons: list[str] = []

    if identity and inst_compat:
        if cycle_conflict:
            yc, ye = _year_of(mc), _year_of(me)
            if yc and ye and yc < ye:
                return Match(e_id, "older_cycle", score, [f"Earlier application cycle ({', '.join(sorted(mc))} vs {', '.join(sorted(me))})"])
            return Match(e_id, "new_cycle", score, [f"Same programme, different cycle ({', '.join(sorted(mc))} vs {', '.join(sorted(me))})"])
        if dl_conflict:
            assert c.deadline and e.deadline
            gap = (c.deadline - e.deadline).days
            if abs(gap) >= cfg.new_cycle_gap_days:
                if gap > 0:
                    return Match(e_id, "new_cycle", score, [f"Same programme, deadline {abs(gap)} days after the earlier record (new cycle)"])
                return Match(e_id, "older_cycle", score, ["Earlier application cycle of a stored opportunity"])
            reasons.append(
                f"Deadline changed from {e.deadline.isoformat()} to {c.deadline.isoformat()}"
                + (" (possible extension)" if gap > 0 else "")
            )
        if url_conflict:
            reasons.append("Application link differs (possibly updated)")
        if same_title and not reasons:
            return Match(e_id, "exact", 100.0, ["Same title" + (", same application link" if app_same else "")
                                                + (", same institution" if inst_same else "")])
        if not same_title:
            reasons.insert(0, f"Very similar title ({t_sort:.0f}%)" + (", same application link" if app_same else ""))
        else:
            reasons.insert(0, "Same title")
        return Match(e_id, "likely", max(score, 90.0), reasons)

    if score >= cfg.likely_threshold and inst_compat:
        return Match(e_id, "likely", score, [f"Very similar title ({score:.0f}%)"] + (["Same institution"] if inst_same else []))
    if score >= cfg.possible_threshold and inst_compat:
        return Match(e_id, "possible", score, [f"Similar title ({score:.0f}%)"])
    if app_same:
        return Match(e_id, "possible", score, ["Same application link, different title"])
    if src_same and score >= 50:
        return Match(e_id, "possible", score, ["Same official source page"])
    if inst_same and score >= 60:
        return Match(e_id, "possible", score, [f"Same institution, related title ({score:.0f}%)"])
    return None


_RANK = {"exact": 0, "new_cycle": 1, "likely": 2, "possible": 3, "older_cycle": 3}


def find_matches(c: Candidate, existing: Iterable[Opportunity], cfg: DuplicateConfig) -> list[Match]:
    """All matches, best first."""
    matches: list[Match] = []
    for o in existing:
        if o.merged_into_id:
            continue
        m = compare(c, candidate_from_opportunity(o), o.id, cfg)
        if m:
            matches.append(m)
    matches.sort(key=lambda m: (_RANK[m.kind], -m.score))
    return matches
