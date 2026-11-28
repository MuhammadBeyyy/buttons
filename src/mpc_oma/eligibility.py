"""Audience matching: Nigerian eligibility, educational level, discipline,
restrictions and funding.

Rules are deliberately conservative: an opportunity is only marked as open to
Nigerians when the text says so (Nigeria / Africa / all nationalities ...).
Anything vaguer is LIKELY or UNKNOWN and is flagged for human review.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from mpc_oma.enums import Discipline, Funding, Level, NigeriaEligibility

_NEG_NIGERIA = [
    r"not (?:open|available|eligible) (?:to|for) (?:applicants from |citizens of |residents of )?nigeria(?:ns?)?",
    r"nigeria(?:ns?)? (?:are|is) (?:not eligible|ineligible|excluded)",
    r"(?:excluding|except(?: for)?|other than) (?:[a-z ,]+, )?nigeria",
    r"nigeria(?:ns)? excluded",
    r"(?:u\.?s\.?|us|american|uk|british|canadian|australian|eu|eea|german|french|indian|kenyan|south african|ghanaian) "
    r"(?:citizens|nationals|residents)(?: and permanent residents)? only",
    r"only (?:open|available) to (?:u\.?s\.?|us|uk|eu|eea|canadian|australian|kenyan|ghanaian|south african) "
    r"(?:citizens|nationals|residents|students)",
    r"must be an? (?:u\.?s\.?|us|uk|british|canadian|australian|eu|kenyan|ghanaian|south african) "
    r"(?:citizen|national|permanent resident|resident)",
    r"(?:citizens|residents) of the (?:united states|united kingdom|european union) only",
]
_POS_EXPLICIT = [
    r"\bnigeria(?:ns?)?\b",
    r"\b(?:africans?|african countries|african nationals|african students|african youths?|africa)\b",
    r"\b(?:sub-saharan africa|west africa|ecowas)\b",
    r"\b(?:all|any) (?:nationalit(?:y|ies)|countries|country)\b",
    r"\bopen to (?:applicants|students|people|youths?|young people)? ?(?:from )?(?:all|any|every) (?:countries|country|nationalit(?:y|ies)|over the world)\b",
    r"\bworld-?wide\b", r"\bopen globally\b", r"\bglobal(?:ly)? open\b", r"\bfrom (?:anywhere|around the world|all over the world)\b",
    r"\bcommonwealth (?:countries|citizens|nations)\b",
    r"\b(?:low|lower|low- and middle|low and middle)[- ]income countries\b", r"\blmics?\b", r"\bdeveloping countries\b",
]
_POS_VAGUE = [
    r"\binternational (?:students|applicants)\b", r"\bglobal\b", r"\bonline\b", r"\bvirtual\b", r"\bremote\b",
    r"\binternational\b",
]

_LEVEL_PATTERNS: dict[Level, list[str]] = {
    Level.SS3: [
        r"\bss ?3\b", r"\bsss ?3\b", r"\bsenior secondary\b", r"\bsecondary school students?\b",
        r"\bhigh school students?\b", r"\bfinal[- ]year secondary\b", r"\bwaec candidates?\b", r"\bssce\b",
        r"\bsecondary schools?\b(?! graduates| leavers)", r"\bhigh school(?:ers)?\b(?! graduates)", r"\bsecondary students?\b",
        r"\bstudents in ss\b", r"\bgrade 12\b", r"\byear 12\b",
    ],
    Level.AWAITING_ADMISSION: [
        r"\bsecondary school (?:graduates|leavers)\b", r"\bschool leavers?\b", r"\bawaiting admission\b",
        r"\bhigh school graduates?\b", r"\bo'?\s?level (?:holders|results)\b", r"\bprospective (?:undergraduates?|university students|students)\b",
        r"\bincoming (?:freshm[ae]n|first[- ]year|undergraduates?|students)\b", r"\badmission seekers?\b",
        r"\b(?:applying|seeking admission) (?:to|into) (?:university|tertiary)\b", r"\bjamb\b", r"\butme\b",
        r"\bpre-?university\b", r"\bgap year\b", r"\bsecured admission\b", r"\bnewly admitted\b",
    ],
    Level.L100: [
        r"\b100 ?(?:-?level|l)\b", r"\bfirst[- ]year (?:students?|undergraduates?)\b", r"\bfreshm[ae]n\b",
        r"\byear (?:1|one) (?:students?|undergraduates?)\b", r"\b1st[- ]year\b", r"\bnewly admitted\b",
    ],
    Level.L200: [
        r"\b200 ?(?:-?level|l)\b", r"\bsecond[- ]year (?:students?|undergraduates?)\b", r"\bsophomores?\b",
        r"\byear (?:2|two) (?:students?|undergraduates?)\b", r"\b2nd[- ]year\b",
    ],
}
_ALL_UNDERGRAD = [
    r"\bundergraduates?\b", r"\buniversity students?\b", r"\b(?:all|any) (?:levels?|years? of study)\b",
    r"\btertiary (?:institution )?students?\b", r"\bpolytechnic students?\b", r"\bcollege students?\b",
    r"\bstudents (?:in|of|at) (?:any )?(?:nigerian )?(?:universit(?:y|ies)|higher institutions?)\b",
    r"\bcurrently enrolled in (?:a|an) (?:accredited )?(?:university|tertiary|higher)\b",
]
_OPEN_TO_ALL = [
    r"\bopen to (?:all|everyone|anyone)\b", r"\banyone\b", r"\beveryone\b", r"\byoung people\b",
    r"\byouths?\b", r"\bteenagers?\b", r"\bstudents? (?:and|or) (?:young )?(?:graduates|professionals)\b",
    r"\bno (?:prior )?(?:experience|qualification)s? (?:required|needed)\b", r"\bbeginners?\b",
    r"\bstudents of all levels\b", r"\bany student\b", r"\ball students\b",
]
_UPPER_ONLY = [
    r"\b(?:300|400|500) ?(?:-?level|l)\b", r"\bpenultimate\b", r"\bfinal[- ]year (?:undergraduates?|university students?|students)\b",
    r"\bpostgraduates?\b", r"\bmaster'?s\b", r"\bph\.?d\b", r"\bdoctoral\b", r"\bgraduates? only\b",
    r"\b(?<!school )(?<!high school )(?:recent )?(?:university )?graduates\b(?! (?:awaiting|of secondary|of high))", r"\bprofessionals?\b", r"\b\d+\+? years?(?: of)? (?:work |professional )?experience\b",
    r"\bmid-career\b", r"\bearly[- ]career\b", r"\bbachelor'?s degree (?:holders|required)\b", r"\bnysc\b", r"\bcorps members?\b",
]

_DISCIPLINE_PATTERNS: dict[Discipline, list[str]] = {
    Discipline.STEM: [
        r"\bstem\b", r"\bscience(?:s)?\b", r"\bengineering\b", r"\bmathematics\b", r"\bmaths?\b", r"\bphysics\b",
        r"\bchemistry\b", r"\bbiology\b", r"\bmedicine\b", r"\bmedical\b", r"\bhealth\b", r"\bpharmacy\b",
        r"\bagricultur\w*\b", r"\bnursing\b", r"\benvironment\w*\b", r"\bclimate\b",
    ],
    Discipline.TECHNOLOGY: [
        r"\btech(?:nology)?\b", r"\bsoftware\b", r"\bcoding\b", r"\bprogramming\b", r"\bcomputer\b", r"\bdata\b",
        r"\bai\b", r"\bartificial intelligence\b", r"\bmachine learning\b", r"\bcyber\w*\b", r"\bdigital\b",
        r"\bdevelopers?\b", r"\bcloud\b", r"\bweb\b", r"\bict\b", r"\brobotics\b",
    ],
    Discipline.BUSINESS: [
        r"\bbusiness\b", r"\bfinance\b", r"\baccounting\b", r"\beconomics\b", r"\bentrepreneur\w*\b", r"\bmarketing\b",
        r"\bcommerc\w*\b", r"\bmanagement\b", r"\bbanking\b", r"\binvestment\b", r"\bstartups?\b", r"\bfintech\b",
    ],
    Discipline.ARTS: [
        r"\bhumanities\b", r"\barts\b", r"\blaw\b", r"\blegal\b", r"\bhistory\b", r"\bliterature\b",
        r"\bphilosophy\b", r"\blanguages?\b", r"\bsocial sciences?\b", r"\bpolitic\w*\b", r"\binternational relations\b",
        r"\bjournalism\b", r"\bcommunication\b", r"\beducation\b", r"\bpublic policy\b", r"\bislamic studies\b",
    ],
    Discipline.CREATIVE: [
        r"\bdesign\b", r"\bart(?:ist|work)?s?\b(?! and humanities)", r"\bfilm\b", r"\bmusic\b", r"\bcreative\w*\b",
        r"\bwriting\b", r"\bwriters?\b", r"\bphotograph\w*\b", r"\bmedia\b", r"\bfashion\b", r"\banimation\b",
        r"\bstorytelling\b", r"\bpoetry\b", r"\bcontent creat\w*\b", r"\bessay\b",
    ],
    Discipline.GENERAL: [
        r"\ball (?:disciplines|fields|courses|courses of study|areas of study)\b", r"\bany (?:discipline|field|course)\b",
        r"\bmultidisciplinary\b", r"\binterdisciplinary\b", r"\bregardless of (?:discipline|field|course)\b",
        r"\bopen to all\b", r"\ball backgrounds\b",
    ],
}

_INSTITUTION_RESTRICT = re.compile(
    r"\b(?:only (?:for|open to) students (?:of|at|in) ([A-Z][\w .'&-]{3,60})|"
    r"must be (?:a )?(?:registered |current |full-time )?students? (?:of|at) ([A-Z][\w .'&-]{3,60})|"
    r"students of ([A-Z][\w .'&-]{3,60}?) only)",
)
_STATE_RESTRICT = re.compile(r"\b(indigenes? of [A-Z][\w ]{2,30}?(?: state)?|[A-Z][a-z]+ state indigenes?)\b", re.I)
_GENDER = re.compile(r"\b(female|women|girls|ladies|young women|male only|boys only)\b", re.I)
_AGE_RANGE = re.compile(r"\b(?:aged?|ages|between(?: the ages of)?)\s*(\d{1,2})\s*(?:-|–|to|and)\s*(\d{1,2})\b", re.I)
_AGE_MAX = re.compile(r"\b(?:under|below|not older than|younger than|maximum age(?: of)?|up to(?: the age of)?|not above)\s*(?:the age of\s*)?(\d{1,2})\b", re.I)
_AGE_MIN = re.compile(r"\b(?:at least|minimum age(?: of)?|over|above|older than|aged)\s*(\d{1,2})\s*(?:years|\+|and above|or older)", re.I)


@dataclass
class EligibilityResult:
    nigeria: NigeriaEligibility = NigeriaEligibility.UNKNOWN
    nigeria_basis: str = ""
    levels: list[str] = field(default_factory=list)
    levels_basis: str = ""
    disciplines: list[str] = field(default_factory=list)
    restrictions: list[str] = field(default_factory=list)
    age_min: Optional[int] = None
    age_max: Optional[int] = None
    upper_level_only: bool = False


def _any(patterns: list[str], text: str) -> Optional[str]:
    for p in patterns:
        m = re.search(p, text, re.I)
        if m:
            return m.group(0)
    return None


def assess_nigeria(eligibility_text: str, location_text: str = "") -> tuple[NigeriaEligibility, str]:
    t = eligibility_text.lower()
    if neg := _any(_NEG_NIGERIA, t):
        return NigeriaEligibility.NOT_ELIGIBLE, f'Eligibility text restricts applicants: "{neg}"'
    if pos := _any(_POS_EXPLICIT, t):
        return NigeriaEligibility.ELIGIBLE, f'Eligibility text mentions "{pos}"'
    loc = location_text.lower()
    if re.search(r"\bnigeria\b|\blagos\b|\babuja\b|\bibadan\b|\bkano\b|\bport harcourt\b|\benugu\b|\bkaduna\b|\bilorin\b", loc):
        return NigeriaEligibility.ELIGIBLE, "Opportunity is based in Nigeria"
    if pos := _any(_POS_EXPLICIT, loc):
        return NigeriaEligibility.ELIGIBLE, f'Location/country mentions "{pos}"'
    if vague := _any(_POS_VAGUE, t + " " + loc):
        return NigeriaEligibility.LIKELY, f'Only general wording ("{vague}"); Nigerian eligibility not stated'
    return NigeriaEligibility.UNKNOWN, "Nigerian eligibility is not stated"


def assess(
    who: Optional[str], levels_text: Optional[str] = None, disciplines_text: Optional[str] = None,
    description: Optional[str] = None, location: Optional[str] = None, country: Optional[str] = None,
    age_text: Optional[str] = None, title: Optional[str] = None, notes: Optional[str] = None,
) -> EligibilityResult:
    res = EligibilityResult()
    elig_text = " ".join(filter(None, [who, levels_text, age_text, notes, description]))
    loc_text = " ".join(filter(None, [country, location, title]))
    res.nigeria, res.nigeria_basis = assess_nigeria(elig_text, loc_text)

    # Educational level (who / levels first; description only as a fallback)
    primary = " ".join(filter(None, [who, levels_text, age_text]))
    level_text = primary if primary.strip() else " ".join(filter(None, [description, title]))
    lv: list[Level] = []
    basis: list[str] = []
    for level, pats in _LEVEL_PATTERNS.items():
        if hit := _any(pats, level_text):
            lv.append(level)
            basis.append(hit)
    if not {Level.L100, Level.L200} & set(lv) and (hit := _any(_ALL_UNDERGRAD, level_text)):
        upper = _any(_UPPER_ONLY, level_text)
        if not upper:
            lv += [Level.L100, Level.L200]
            basis.append(hit)
    upper_hit = _any(_UPPER_ONLY, level_text)
    open_hit = _any(_OPEN_TO_ALL, level_text)
    if not lv and open_hit:
        lv = [Level.SS3, Level.AWAITING_ADMISSION, Level.L100, Level.L200]
        basis.append(f"general audience ({open_hit})")
    if upper_hit:
        if not lv:
            res.upper_level_only = True
        lv.append(Level.OTHER)
        basis.append(upper_hit)
    res.levels = [x.name for x in dict.fromkeys(lv)]
    res.levels_basis = "; ".join(dict.fromkeys(basis)) if basis else "Educational level not stated"

    # Disciplines: any discipline the opportunity is about or limited to
    disc_text = " ".join(filter(None, [disciplines_text, who, title, description]))
    ds = [d.name for d, pats in _DISCIPLINE_PATTERNS.items() if _any(pats, disc_text)]
    if Discipline.GENERAL.name in ds and len(ds) > 1 and not disciplines_text:
        ds = [d for d in ds if d != Discipline.GENERAL.name] + [Discipline.GENERAL.name]
    res.disciplines = ds

    # Restrictions
    full = " ".join(filter(None, [who, levels_text, age_text, notes, description]))
    if m := _INSTITUTION_RESTRICT.search(full):
        inst = next(g for g in m.groups() if g)
        res.restrictions.append(f"Restricted to students of {inst.strip(' .')}")
    if m := _STATE_RESTRICT.search(full):
        res.restrictions.append(f"Restricted to {m.group(1)}")
    if m := _GENDER.search(" ".join(filter(None, [who, title]))):
        res.restrictions.append(f"Gender-specific: {m.group(1).lower()}")
    age_src = " ".join(filter(None, [age_text, who, description]))
    if m := _AGE_RANGE.search(age_src):
        a, b = int(m.group(1)), int(m.group(2))
        if 5 <= a < b <= 99:
            res.age_min, res.age_max = a, b
    else:
        if m := _AGE_MAX.search(age_src):
            res.age_max = int(m.group(1))
        if m := _AGE_MIN.search(age_src):
            res.age_min = int(m.group(1))
    if res.age_min is not None or res.age_max is not None:
        res.restrictions.append(
            "Age limit: " + (f"{res.age_min}" if res.age_min is not None else "") + "-"
            + (f"{res.age_max}" if res.age_max is not None else "")
        )
    if disciplines_text and Discipline.GENERAL.name not in ds and ds:
        res.restrictions.append("Limited to: " + disciplines_text)
    return res


# ---------------------------------------------------------------------------
# Funding / cost
# ---------------------------------------------------------------------------

_FULL = re.compile(r"\b(fully[- ]funded|full scholarships?|full funding|full tuition|all expenses? paid|100% funded|fully sponsored|covers? all costs)\b", re.I)
_PARTIAL = re.compile(r"\b(partial(?:ly)?[- ]?(?:funded|scholarships?|funding|tuition)?|tuition (?:waiver|discount)|up to \d+ ?%|\d+ ?% (?:tuition|discount|off)|subsidi[sz]ed)\b", re.I)
_FREE = re.compile(
    r"\b(free of charge|for free|at no cost|no cost|no fees?|free to (?:apply|attend|join|enter|register|participate)|"
    r"no (?:application|registration|participation) fees?|completely free|100% free|"
    r"free (?:online |self-paced )?(?:course|training|access|registration|programme|program|webinar|event|resource|certificat\w*)|"
    r"tuition-free|^free$|^free\b|\(free\)|costs? nothing)",
    re.I,
)
_PAID = re.compile(
    r"(?:\b(?:registration|application|participation|tuition|course|programme|program|entry) fees?\b(?! waived| not)|"
    r"\bpaid (?:course|programme|program|event|ticket)\b|\btickets?\b|\bcosts? (?:₦|\$|£|€|ngn|usd)|\bfee of\b|"
    r"\bpay (?:₦|\$|£|€|a fee)|\b(?:₦|ngn|n)\s?\d[\d,]*(?:\.\d+)?\s*(?:fee|registration|to (?:apply|register)))",
    re.I,
)


def assess_funding(cost_text: Optional[str], offers: Optional[str] = None, description: Optional[str] = None) -> tuple[Funding, str]:
    """Funding is only set from explicit wording. Silence about fees != free."""
    primary = (cost_text or "").strip()
    for txt, where in ((primary, "cost field"), (" ".join(filter(None, [offers, description])), "description")):
        if not txt:
            continue
        if _FULL.search(txt):
            return Funding.FULLY_FUNDED, f"Stated in {where}"
        if _PARTIAL.search(txt):
            return Funding.PARTIALLY_FUNDED, f"Stated in {where}"
        if _FREE.search(txt) and not (where == "cost field" and _PAID.search(txt) and "free" not in txt.lower()[:6]):
            return Funding.FREE, f"Stated in {where}"
        if _PAID.search(txt) or (where == "cost field" and re.search(r"\bpaid\b|₦|\$|£|€", txt, re.I)):
            return Funding.PAID, f"Stated in {where}"
    return Funding.UNKNOWN, "Cost or funding is not stated"
