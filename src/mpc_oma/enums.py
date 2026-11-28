"""Fixed vocabularies used across the application.

The six publication categories are fixed by the MPC Ummah Opportunity
publication format and must not be renamed or extended.
"""

from __future__ import annotations

from enum import Enum


class Category(str, Enum):
    SCHOLARSHIPS = "Scholarships"
    INTERNSHIPS = "Internships and Industrial Training"
    COMPETITIONS = "Competitions and Awards"
    COURSES = "Free Courses and Learning Resources"
    CONFERENCES = "Conferences, Events and Networking"
    LEADERSHIP = "Leadership, Volunteering and Community Development"

    @property
    def number(self) -> int:
        return CATEGORY_ORDER.index(self) + 1


CATEGORY_ORDER: list[Category] = [
    Category.SCHOLARSHIPS,
    Category.INTERNSHIPS,
    Category.COMPETITIONS,
    Category.COURSES,
    Category.CONFERENCES,
    Category.LEADERSHIP,
]


class QualityStatus(str, Enum):
    READY_FOR_REVIEW = "READY FOR REVIEW"
    INCOMPLETE = "INCOMPLETE INFORMATION"
    DUPLICATE_SUSPECTED = "DUPLICATE SUSPECTED"
    EXPIRED = "EXPIRED"
    NOT_ELIGIBLE = "NOT ELIGIBLE FOR TARGET AUDIENCE"
    REQUIRES_VERIFICATION = "REQUIRES VERIFICATION"
    APPROVED = "APPROVED FOR PUBLICATION"
    REJECTED = "REJECTED"


# Statuses set by a person; automatic re-validation never overrides them.
HUMAN_STATUSES = {QualityStatus.APPROVED, QualityStatus.REJECTED}


class Funding(str, Enum):
    FULLY_FUNDED = "Fully funded"
    PARTIALLY_FUNDED = "Partially funded"
    FREE = "Free"
    PAID = "Paid"
    UNKNOWN = "Unknown"


class NigeriaEligibility(str, Enum):
    ELIGIBLE = "Open to Nigerians"
    LIKELY = "Probably open to Nigerians (confirm)"
    NOT_ELIGIBLE = "Not open to Nigerians"
    UNKNOWN = "Not established"


class Level(str, Enum):
    SS3 = "SS3"
    AWAITING_ADMISSION = "Secondary school graduates awaiting admission"
    L100 = "100-level students"
    L200 = "200-level students"
    OTHER = "Other eligible applicants"


TARGET_LEVELS = {Level.SS3, Level.AWAITING_ADMISSION, Level.L100, Level.L200}


class Discipline(str, Enum):
    STEM = "Science and STEM"
    BUSINESS = "Commercial and Business"
    ARTS = "Arts and Humanities"
    TECHNOLOGY = "Technology"
    CREATIVE = "Creative disciplines"
    GENERAL = "General or multidisciplinary"


class DeadlineType(str, Enum):
    FIXED = "fixed"
    ONGOING = "ongoing"
    ROLLING = "rolling"
    AMBIGUOUS = "ambiguous"
    UNKNOWN = "unknown"


class DuplicateClass(str, Enum):
    EXACT = "Exact duplicate"
    LIKELY = "Likely duplicate"
    POSSIBLE = "Possible related opportunity"


class OpportunityState(str, Enum):
    OPEN = "Open"
    CLOSED = "Closed"
    UPCOMING = "Upcoming"
    ONGOING = "Ongoing"
    UNKNOWN = "Unknown"


def level_summary(levels: list[str]) -> str:
    """Human-readable audience classification for a list of Level names."""
    lv = [Level[x] for x in levels if x in Level.__members__]
    targets = [x for x in lv if x in TARGET_LEVELS]
    if len(targets) > 1:
        return "Multiple eligible educational levels (" + ", ".join(x.value for x in targets) + ")"
    if len(targets) == 1:
        return targets[0].value
    if Level.OTHER in lv:
        return Level.OTHER.value
    return "Not established"
