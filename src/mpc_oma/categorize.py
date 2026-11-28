"""Category suggestion for the six official MPC Ummah Opportunity categories.

The suggestion is keyword based and always overridable by the reviewer.
Financial assistance -> Scholarships. Entrepreneurship is placed under the
closest existing category (grants -> Scholarships, pitch competitions ->
Competitions, accelerators/bootcamps -> Free Courses). No other category
can ever be produced.
"""

from __future__ import annotations

import re
from typing import Optional

from mpc_oma.enums import CATEGORY_ORDER, Category

# Phrases used to recognise a category name in a heading, column or user input.
_HINT_ALIASES: dict[Category, list[str]] = {
    Category.SCHOLARSHIPS: [
        "scholarship", "scholarships", "financial assistance", "financial aid", "bursary", "bursaries",
        "grants", "grant", "funding", "funding opportunities", "scholarships and grants",
        "scholarships & grants", "scholarships and financial assistance", "financial support",
    ],
    Category.INTERNSHIPS: [
        "internship", "internships", "industrial training", "internships and industrial training",
        "internships & industrial training", "internships & it", "internships and it", "siwes",
        "it placement", "placements", "internship opportunity", "graduate trainee", "apprenticeships", "work experience", "jobs and internships",
    ],
    Category.COMPETITIONS: [
        "competition", "competitions", "awards", "competitions and awards", "competitions & awards",
        "contests", "hackathons", "challenges", "prizes", "olympiads", "award", "contest", "hackathon",
    ],
    Category.COURSES: [
        "free courses", "courses", "free courses and learning resources", "free courses & learning resources",
        "learning resources", "learning", "training", "trainings", "online courses", "bootcamps",
        "skills", "resources", "e-learning", "certifications", "free learning resources", "course", "free course", "resource",
    ],
    Category.CONFERENCES: [
        "conferences", "conference", "events", "networking", "conferences, events and networking",
        "conferences, events & networking", "events and networking", "summits", "webinars", "workshops",
        "conferences and events", "event", "summit", "webinar", "workshop",
    ],
    Category.LEADERSHIP: [
        "leadership", "volunteering", "community development", "leadership, volunteering and community development",
        "leadership, volunteering & community development", "leadership and volunteering",
        "leadership programmes", "volunteer opportunities", "fellowships", "community service",
        "ambassador programmes", "youth programmes", "fellowship", "volunteering opportunity", "volunteer",
    ],
}

_KEYWORDS: dict[Category, list[tuple[str, float]]] = {
    Category.SCHOLARSHIPS: [
        (r"scholarships?", 5), (r"bursar(?:y|ies)", 5), (r"tuition", 2), (r"financial (?:aid|assistance|support)", 4),
        (r"grants?", 3), (r"fully[- ]funded", 1.5), (r"stipend", 1), (r"study (?:in|abroad)", 1.5),
        (r"undergraduate award", 2), (r"education fund", 3), (r"seed funding", 2.5), (r"funding for", 1.5),
    ],
    Category.INTERNSHIPS: [
        (r"internships?", 6), (r"industrial training", 6), (r"\bsiwes\b", 6), (r"\bintern\b", 4),
        (r"placement", 2.5), (r"work experience", 3), (r"graduate trainee", 4), (r"apprenticeships?", 4),
        (r"work[- ]study", 3), (r"job shadow", 3), (r"externship", 4),
    ],
    Category.COMPETITIONS: [
        (r"competitions?", 5), (r"contests?", 5), (r"hackathons?", 5), (r"olympiads?", 5), (r"challenge", 3),
        (r"\bprizes?\b", 3), (r"awards?\b", 2.5), (r"essay (?:writing )?competition", 3), (r"quiz", 3),
        (r"pitch(?:ing)? (?:competition|contest|event)", 3), (r"winners?", 1.5), (r"debate", 2.5), (r"science fair", 3),
    ],
    Category.COURSES: [
        (r"courses?", 4), (r"\bmooc\b", 5), (r"bootcamps?", 4), (r"certifications?", 2.5), (r"certificates?", 1.5),
        (r"self[- ]paced", 3), (r"online learning", 4), (r"learning (?:path|resources?|platform)", 4),
        (r"tutorials?", 3), (r"training (?:programme|program)", 2), (r"\bacademy\b", 1.5), (r"\blearn\b", 1),
        (r"free (?:online )?training", 3), (r"accelerator", 2), (r"incubat(?:or|ion)", 2), (r"coding", 1),
        (r"curriculum", 1), (r"e-?learning", 4), (r"skill(?:s|ing)", 1),
    ],
    Category.CONFERENCES: [
        (r"conferences?", 6), (r"summits?", 5), (r"webinars?", 5), (r"workshops?", 3), (r"symposium", 5),
        (r"networking", 3), (r"expo\b", 4), (r"career fair", 5), (r"meet-?ups?", 4), (r"\bforum\b", 3),
        (r"\bevent\b", 2), (r"seminar", 4), (r"panel", 1.5), (r"festival", 3),
    ],
    Category.LEADERSHIP: [
        (r"leadership", 5), (r"volunteer(?:s|ing)?", 5), (r"community (?:development|service|impact|project)", 4),
        (r"ambassadors?", 4), (r"fellowships?", 2.5), (r"youth (?:programme|program|council|parliament)", 3),
        (r"mentorship programme", 2), (r"civic", 3), (r"changemakers?", 3), (r"social impact", 2.5),
        (r"advocacy", 2.5), (r"service learning", 3), (r"model united nations", 3), (r"exchange programme", 2),
    ],
}

_COMPILED = {
    cat: [(re.compile(r"\b" + pat + r"\b", re.I), w) for pat, w in pats] for cat, pats in _KEYWORDS.items()
}


def category_from_hint(text: Optional[str], strict: bool = False) -> Optional[Category]:
    """Map a heading, column value or user input to an official category.

    ``strict`` requires the whole text to be a category name (used for headings).
    Accepts numbers 1-6 and enum names too.
    """
    if not text:
        return None
    t = re.sub(r"\s+", " ", text.strip().lower()).strip(" :.-#*")
    t = re.sub(r"^\d\s*[.)-]\s*", "", t) if not t.isdigit() else t
    if t.isdigit() and 1 <= int(t) <= 6:
        return CATEGORY_ORDER[int(t) - 1]
    for cat in CATEGORY_ORDER:
        if t in (cat.value.lower(), cat.name.lower()):
            return cat
    for cat, aliases in _HINT_ALIASES.items():
        if t in aliases:
            return cat
    if strict:
        return None
    best: tuple[float, Optional[Category]] = (0, None)
    for cat, aliases in _HINT_ALIASES.items():
        for a in aliases:
            if re.search(r"\b" + re.escape(a) + r"\b", t):
                best = max(best, (len(a), cat), key=lambda x: x[0])
    return best[1]


def suggest_category(
    title: Optional[str], description: Optional[str] = None, offers: Optional[str] = None,
    hint: Optional[str] = None, who: Optional[str] = None,
) -> tuple[Category, float, str]:
    """Return (category, confidence 0-1, explanation)."""
    hint_cat = category_from_hint(hint)
    scores: dict[Category, float] = {c: 0.0 for c in CATEGORY_ORDER}
    for cat, pats in _COMPILED.items():
        for rx, w in pats:
            if title and rx.search(title):
                scores[cat] += w * 2.0
            for txt, mult in ((description, 0.6), (offers, 0.6), (who, 0.3)):
                if txt and rx.search(txt):
                    scores[cat] += w * mult
    # Pitch competitions/prizes for startups are competitions, not scholarships.
    if title and re.search(r"\b(competition|challenge|contest|hackathon)\b", title, re.I):
        scores[Category.COMPETITIONS] += 4
    if hint_cat is not None:
        scores[hint_cat] += 8
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    best, best_score = ranked[0]
    second = ranked[1][1]
    if best_score <= 0:
        # Placeholder only: confidence 0 forces the reviewer to choose.
        return Category.LEADERSHIP, 0.0, "No category keywords found; choose the category manually"
    confidence = min(1.0, (best_score - second) / max(best_score, 1) + (0.3 if best_score >= 8 else 0))
    source = "source heading/column" if hint_cat == best else "keywords"
    return best, round(confidence, 2), f"Suggested from {source}"
