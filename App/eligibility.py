
"""
Pac AI - Eligibility Screening
Pacific Global, Bangladesh

These are Pacific Global's internal agency rules,
not universal Canadian university admission requirements.
"""

import re
from datetime import date
from functools import lru_cache

from App.database import load_data


BACHELORS_MIN_GPA = 3.25
BACHELORS_DIRECT_MIN_GPA = 4.00
MASTERS_MIN_CGPA = 2.80


def _number(value):
    if value is None or value == "":
        return None

    try:
        return float(value)
    except (ValueError, TypeError):
        return None


# -----------------------------------------
# BACHELOR'S GPA CHECK
# -----------------------------------------

def check_bachelors_gpa(ssc_gpa=None, hsc_gpa=None):
    ssc = _number(ssc_gpa)
    hsc = _number(hsc_gpa)

    for exam, value in {"SSC": ssc, "HSC": hsc}.items():

        if value is not None and not 0 <= value <= 5:
            return {
                "status": "clarify",
                "message": (
                    f"Please confirm your {exam} GPA "
                    "on a 5.00 scale."
                ),
            }

        if value is not None and value < BACHELORS_MIN_GPA:
            return {
                "status": "not_eligible",
                "message": (
                    f"Your {exam} GPA is {value:.2f}, which is "
                    f"below Pacific Global's minimum of "
                    f"{BACHELORS_MIN_GPA:.2f}. "
                    "Unfortunately, we cannot proceed with "
                    "our regular Bachelor's or pathway route. "
                    "You may contact our counsellor to discuss "
                    "other options. This is an agency policy, "
                    "not a universal Canadian admission rule."
                ),
            }

    missing = []

    if ssc is None:
        missing.append("SSC GPA")

    if hsc is None:
        missing.append("HSC GPA")

    if missing:
        return {
            "status": "missing",
            "message": "Please share your " + " and ".join(missing),
        }

    if (
        ssc >= BACHELORS_DIRECT_MIN_GPA
        and hsc >= BACHELORS_DIRECT_MIN_GPA
    ):
        return {
            "status": "direct_baseline",
            "message": (
                "Your SSC and HSC GPAs meet Pacific Global's "
                "initial direct Bachelor's academic baseline. "
                "Other admission and English requirements "
                "still need to be checked."
            ),
        }

    return {
        "status": "pathway_review",
        "message": (
            "Your SSC and HSC GPAs meet our minimum of 3.25 "
            "for initial pathway screening. However, "
            "you do not meet our 4.00/4.00 direct-entry "
            "GPA baseline. We can review suitable pathways, "
            "subject to their specific requirements."
        ),
    }


# -----------------------------------------
# BACHELOR'S HSC YEAR CHECK
# -----------------------------------------

def check_bachelors_hsc_year(hsc_year):

    if hsc_year is None:
        return {
            "status": "missing",
            "message": "What year did you complete your HSC?",
        }

    try:
        year = int(hsc_year)
    except (ValueError, TypeError):
        return {
            "status": "clarify",
            "message": "Please provide a valid HSC passing year.",
        }

    if year <= 2023:
        return {
            "status": "not_eligible",
            "message": (
                f"You completed HSC in {year}. "
                "Under Pacific Global's current policy, "
                "we cannot proceed with the regular "
                "Bachelor's route for this passing year. "
                "Please contact our counsellor to discuss "
                "possible alternatives."
            ),
        }

    if year == 2024:
        return {
            "status": "review_required",
            "message": (
                "Since you completed HSC in 2024, "
                "are you currently enrolled in a Bachelor's "
                "program in Bangladesh? If yes, please "
                "share your university, subject and "
                "enrolment year for counsellor review."
            ),
        }

    return {
        "status": "year_acceptable",
        "message": (
            "Your HSC passing year meets our initial "
            "recency screening. Other requirements "
            "still need to be checked."
        ),
    }


# -----------------------------------------
# MASTER'S CGPA CHECK
# -----------------------------------------

def check_masters_cgpa(cgpa):

    value = _number(cgpa)

    if value is None:
        return {
            "status": "missing",
            "message": (
                "What is your Bachelor's CGPA "
                "out of 4.00?"
            ),
        }

    if not 0 <= value <= 4:
        return {
            "status": "clarify",
            "message": (
                "Please confirm your Bachelor's CGPA "
                "on a 4.00 scale."
            ),
        }

    if value < MASTERS_MIN_CGPA:
        return {
            "status": "not_eligible",
            "message": (
                f"Your Bachelor's CGPA is {value:.2f}, "
                f"which is below Pacific Global's minimum "
                f"of {MASTERS_MIN_CGPA:.2f}. "
                "Unfortunately, we cannot proceed with "
                "our regular Master's counselling route. "
                "You may contact a counsellor for alternatives. "
                "This is not a universal Canadian university "
                "admission decision."
            ),
        }

    return {
        "status": "cgpa_acceptable",
        "message": (
            "Your CGPA meets Pacific Global's initial "
            "Master's screening minimum. Other academic "
            "and English requirements still apply."
        ),
    }


# -----------------------------------------
# MASTER'S STUDY GAP AND AGE
# -----------------------------------------

def check_masters_graduation(
    graduation_year,
    degree_type=None,
    job_experience=None,
    age=None,
    graduation_month=None,
    today=None,
):

    if graduation_year is None:
        return {
            "status": "missing_year",
            "message": (
                "What year did you complete your "
                "Bachelor's degree?"
            ),
        }

    try:
        year = int(graduation_year)
    except (ValueError, TypeError):
        return {
            "status": "clarify",
            "message": "Please confirm your graduation year.",
        }

    degree = (degree_type or "").lower().replace(".", "").strip()

    is_bsc = degree in (
        "bsc",
        "bachelor of science",
    )

    # Special BSc rule for graduation before 2000
    if is_bsc and year < 2000:

        if age is None:
            return {
                "status": "ask_age",
                "message": (
                    "May I know your current age? "
                    "We need it for our initial "
                    "counsellor review."
                ),
            }

        if int(age) >= 50:
            return {
                "status": "age_review",
                "message": (
                    "Thank you for sharing your age. "
                    "Your application needs an individual "
                    "Pacific Global counsellor review."
                ),
            }

    # Study gap: more than six months since graduation.
    # Without the month, a recent year may or may not be over six months.
    today = today or date.today()
    month_now = today.year * 12 + today.month
    month = int(graduation_month or 0)

    if month:
        over_six_months = month_now - (year * 12 + month) > 6
        unsure = False
    else:
        over_six_months = month_now - (year * 12 + 12) > 6
        unsure = (
            not over_six_months
            and month_now - (year * 12 + 1) > 6
        )

    if over_six_months or unsure:

        if job_experience is None:
            return {
                "status": "ask_job",
                "message": (
                    "Since completing your Bachelor's degree, "
                    "have you been working or involved in "
                    "any other activities?"
                ),
            }

        if job_experience is False and unsure:
            return {
                "status": "ask_month",
                "message": (
                    "In which month did you finish your "
                    "Bachelor's degree?"
                ),
            }

        if job_experience is False:
            return {
                "status": "gap_review",
                "message": (
                    "Your study gap requires individual "
                    "counsellor review. Please contact "
                    "Pacific Global to discuss your options."
                ),
            }

    return {
        "status": "continue",
        "message": (
            "We can continue reviewing your Master's "
            "academic and English requirements."
        ),
    }


# -----------------------------------------
# APPROVED MOI UNIVERSITY CHECK
# -----------------------------------------

def _normalize_name(name):
    return re.sub(
        r"[^a-z0-9]+",
        " ",
        str(name or "").casefold(),
    ).strip()


@lru_cache(maxsize=1)
def _moi_index():
    """
    Load approved universities exclusively from
    the agency's MOI Excel database.

    No university names are hardcoded here.
    """

    database = load_data()
    records = database["moi"]

    index = {}

    for row in records:
        institution = str(
            row.get("Bangladesh Institution") or ""
        ).strip()

        abbreviation = str(
            row.get("Abbreviation") or ""
        ).strip()

        if not institution:
            continue

        index[_normalize_name(institution)] = institution

        if abbreviation:
            index[_normalize_name(abbreviation)] = institution

    return index


def check_moi_institution(institution, level="masters"):
    """
    Check Pacific Global's approved MOI source list.

    A listed institution does NOT guarantee MOI
    acceptance by a Canadian university or program.
    """

    if level != "masters":
        return {
            "status": "not_applicable",
            "message": (
                "MOI is not an accepted English-language "
                "route for Pacific Global's Bachelor's "
                "screening. IELTS or PTE is required."
            ),
        }

    if not institution or not str(institution).strip():
        return {
            "status": "ask_institution",
            "message": (
                "Which university or college awarded "
                "your Bachelor's degree? I'll check "
                "our approved MOI list."
            ),
        }

    normalized = _normalize_name(institution)
    approved = _moi_index().get(normalized)

    if approved:
        return {
            "status": "agency_listed",
            "institution": approved,
            "message": (
                f"{approved} is included in Pacific Global's "
                "Master's MOI source list. However, acceptance "
                "depends on the Canadian university and "
                "specific Master's program. We must verify "
                "their requirements before proceeding."
            ),
        }

    return {
        "status": "not_listed",
        "institution": str(institution),
        "message": (
            f"{institution} is not on Pacific Global's "
            "approved Master's MOI list. We cannot use "
            "MOI alone for this agency route. Please "
            "provide an IELTS, PTE or Duolingo result, "
            "or speak with a counsellor about alternatives. "
            "This does not mean Canadian universities "
            "have rejected your application."
        ),
    }
