"""
Pac AI - tools the AI can use to answer questions

The AI chooses a tool and fills in the details. Python does the searching,
the fee maths and the eligibility check, so the AI never works these out by
itself. No tool changes the student's saved details.
"""

import re
from functools import lru_cache

from App.chatbot import (
    LABELS,
    FOLLOW_UPS,
    DATABASE_COUNTRIES,
    check_eligibility,
    find_programs,
    missing_details,
)
from App.database import (
    DATA_DIR,
    MASTER_DATABASE,
    _read_sheet,
    load_master_courses,
    search_courses,
)


# Bank/FDR estimates for Canada in lakh BDT, from the rulebook
FDR_BACHELORS = 60
FDR_MASTERS = 40
FDR_SPOUSE = 20
FDR_CHILD = 10

SHORT_NAMES = {
    "tmu": "toronto metropolitan",
    "ryerson": "toronto metropolitan",
    "unb": "new brunswick",
    "uvic": "victoria",
    "tru": "thompson rivers",
    "fdu": "fairleigh dickinson",
    "msvu": "mount saint vincent",
    "wlu": "wilfrid laurier",
    "laurier": "wilfrid laurier",
    "uwindsor": "windsor",
    "uofm": "manitoba",
    "apu": "asia pacific",
    "sfu": "simon fraser",
}


# -----------------------------------------
# FEES
# -----------------------------------------

def _shortest_months(duration):
    """'12–16 mo' -> 12, '1.5 yrs' -> 18. None if it is not clear."""

    match = re.fullmatch(
        r"\s*(\d+(?:\.\d+)?)(?:\s*[-–]\s*\d+(?:\.\d+)?)?\s*"
        r"(mo|month|months|yr|yrs|year|years)\s*",
        str(duration or ""), re.IGNORECASE,
    )

    if not match:
        return None

    number = float(match.group(1))
    return number * 12 if match.group(2).lower().startswith("y") else number


def comparable_fee(row):
    """
    Return (amount, period) that can be compared inside one country, or
    (None, None) if the fee is unclear.

    Malaysia lists whole-course fees. The other countries use yearly fees,
    so whole-program fees in Canada are turned into a yearly amount.
    """

    amount = row.get("tuition_amount")
    basis = str(row.get("tuition_basis") or "").lower()

    if amount in (None, ""):
        return None, None

    amount = float(amount)

    if row["country"] == "Malaysia":
        return amount, "whole course"

    if "full program" in basis:
        months = _shortest_months(row.get("duration"))

        if not months:
            return None, None

        return round(amount * 12 / max(months, 12)), "year (estimate)"

    if "per year" in basis or "annual" in basis:
        return amount, "year"

    return None, None


# -----------------------------------------
# HELPERS
# -----------------------------------------

def _level(value, profile):
    text = str(value or profile.get("level") or "").lower()

    if text.startswith("m"):
        return "masters"
    if text.startswith("b"):
        return "bachelors"
    return None


def _country(value, profile):
    wanted = str(
        value or profile.get("target_country") or "Canada"
    ).strip().lower()
    return next(
        (c for c in DATABASE_COUNTRIES if c.lower() == wanted), None
    )


GENERIC = {
    "university", "of", "the", "college", "institute", "and", "international",
}


def _words(name):
    return re.findall(r"[a-z0-9]+", str(name).lower())


def find_universities(name, country=None):
    """University names in our data that match what the student wrote."""

    text = " ".join(_words(name))
    text = SHORT_NAMES.get(text, text)
    words = [w for w in text.split() if w not in GENERIC] or text.split()

    if not words:
        return []

    names = dict.fromkeys(
        row["university_name"] for row in load_master_courses()
        if country is None or row["country"] == country
    )
    return [n for n in names if set(words) <= set(_words(n))]


def _programs(country, level, subject, universities=None):
    if subject:
        rows = find_programs(
            {"level": level, "preferred_subject": subject}, country
        )
    else:
        rows = search_courses(country, level, "", limit=5000)

    if universities is not None:
        rows = [r for r in rows if r["university_name"] in universities]

    return rows


def _fits_scores(row, profile):
    """True/False for Canada Master's. None when we cannot tell."""

    if not row.get("typical_min_cgpa") or profile.get("cgpa") is None:
        return None

    if profile["cgpa"] < float(row["typical_min_cgpa"]):
        return False

    columns = {
        "IELTS": ("ielts_overall", "ielts_min_band"),
        "PTE": ("pte_overall", "pte_min_communicative"),
        "Duolingo": ("duolingo_overall", "duolingo_min_subscore"),
    }.get(profile.get("english_test"))

    score = profile.get("english_score")
    lowest = profile.get("english_lowest")

    if not columns or score is None or lowest is None:
        return None

    if not row.get(columns[0]) or not row.get(columns[1]):
        return False

    return (
        score >= float(row[columns[0]]) and lowest >= float(row[columns[1]])
    )


def _summary(row, profile):
    fee, period = comparable_fee(row)
    item = {
        "program": row["course_name"],
        "university": row["university_name"],
        "country": row["country"],
        "campus": row.get("campuses"),
        "duration": row.get("duration"),
        "intakes": row.get("intakes"),
        "fee_as_listed": row.get("tuition_quote") or "not listed",
        "fee_to_compare": (
            f"{row['currency']} {fee:,.0f} per {period}" if fee is not None
            else "unclear, a counsellor must confirm"
        ),
        "pathway": "yes" if row.get("route_review") == "Pathway" else None,
    }

    if row.get("ielts_overall"):
        item["needs"] = (
            f"CGPA {row['typical_min_cgpa']}, IELTS {row['ielts_overall']} "
            f"(lowest {row['ielts_min_band']})"
        )

    fits = _fits_scores(row, profile)

    if fits is not None:
        item["student_scores_are_enough"] = fits

    return {k: v for k, v in item.items() if v not in (None, "")}


@lru_cache(maxsize=1)
def _university_rows():
    return _read_sheet(MASTER_DATABASE, "Universities")


@lru_cache(maxsize=1)
def _bachelors_guide():
    return _read_sheet(
        DATA_DIR / "Pac_Canada_Bachelors_Tuition_Scholarships_2026_2027.xlsx",
        "2026 Cost Scholarship Guide",
    )


def _about(name, level):
    row = next(
        (r for r in _university_rows() if r["university_name"] == name), {}
    )
    guide = next(
        (r for r in _bachelors_guide()
         if row.get("country") == "Canada" and r.get("University")
         and set(_words(r["University"])) - GENERIC <= set(_words(name))),
        {},
    )

    info = {
        "university": name,
        "country": row.get("country"),
        "city": row.get("provider_city_source"),
        "type": row.get("provider_type"),
        "ranking": row.get("ranking_source"),
        "application_fee": row.get("application_fee_quote"),
        "highlights": row.get("highlights"),
    }

    if level != "bachelors":
        info["masters_scholarships"] = row.get("scholarships_quote")

    if level != "masters":
        info["bachelors_scholarships"] = guide.get(
            "Top scholarships for INTERNATIONAL students"
        )
        info["bachelors_scholarship_conditions"] = guide.get(
            "Eligibility cautions"
        )

    return {k: v for k, v in info.items() if v not in (None, "")}


# -----------------------------------------
# THE TOOLS
# -----------------------------------------

def search_programs(
    profile, country=None, level=None, subject=None, university=None,
    max_fee=None, intake=None, cheapest_first=False,
):
    level = _level(level, profile)
    place = _country(country, profile)

    if place is None:
        return {
            "error": f"No course data for {country or 'that country'}. "
                     f"We have: {', '.join(DATABASE_COUNTRIES)}."
        }

    if level is None:
        return {"error": "Ask if they want a Bachelor's or a Master's."}

    universities = None

    if university:
        universities = find_universities(university, place)

        if not universities:
            return {"error": f"{university} is not in our {place} list."}

    rows = _programs(place, level, subject, universities)
    total = len(rows)
    result = {"country": place, "level": level, "subject": subject}

    if intake:
        listed = [r for r in rows if r.get("intakes")]
        rows = [
            r for r in listed
            if str(intake).strip().lower()[:3] in r["intakes"].lower()
        ]

        if not listed:
            result["intake_note"] = "Intakes are not listed for these."

    if max_fee is not None or cheapest_first:
        priced = [r for r in rows if comparable_fee(r)[0] is not None]
        result["left_out_because_fee_is_unclear"] = len(rows) - len(priced)

        if priced:
            result["cheapest_fee_found"] = _summary(
                min(priced, key=lambda r: comparable_fee(r)[0]), profile
            )["fee_to_compare"]

        rows = priced

        if max_fee is not None:
            rows = [r for r in rows if comparable_fee(r)[0] <= max_fee]

        rows.sort(key=lambda r: comparable_fee(r)[0])

    result["matches"] = len(rows)
    result["searched"] = total
    result["programs"] = [_summary(r, profile) for r in rows[:6]]
    return result


def compare_universities(profile, universities, level=None, subject=None):
    level = _level(level, profile)

    if level is None:
        return {"error": "Ask if they want a Bachelor's or a Master's."}

    subject = (
        subject or profile.get("preferred_subject")
        or profile.get("bachelors_major")
    )
    compared, not_found = [], []

    for wanted in universities[:4]:
        names = find_universities(wanted)

        if not names:
            not_found.append(wanted)

        for name in names[:2]:
            country = next(
                r["country"] for r in load_master_courses()
                if r["university_name"] == name
            )
            rows = _programs(country, level, subject, [name])
            fees = [
                (comparable_fee(r), r["currency"]) for r in rows
                if comparable_fee(r)[0] is not None
            ]
            item = _about(name, level)
            item["country"] = country
            item["matching_programs"] = len(rows)

            if fees:
                amounts = [fee[0] for fee, _ in fees]
                period = (
                    "whole course" if country == "Malaysia" else "year"
                )
                low, high = min(amounts), max(amounts)
                item["fee_range"] = (
                    f"{fees[0][1]} {low:,.0f}"
                    + (f" to {high:,.0f}" if high > low else "")
                    + f" per {period}"
                )

            item["programs"] = [_summary(r, profile) for r in rows[:4]]
            compared.append(item)

    return {
        "level": level, "subject": subject,
        "universities": compared, "not_in_our_list": not_found,
    }


def university_info(profile, university, level=None):
    names = find_universities(university)

    if not names:
        return {"error": f"{university} is not in our list."}

    level = _level(level, profile)
    result = []

    for name in names[:2]:
        info = _about(name, level)
        info["programs_in_our_list"] = sum(
            r["university_name"] == name and level in (None, r["degree"])
            for r in load_master_courses()
        )
        result.append(info)

    return {"universities": result}


def list_scholarships(profile, level=None):
    """Canadian universities with scholarship notes in our data."""

    level = _level(level, profile)

    if level is None:
        return {"error": "Ask if they want a Bachelor's or a Master's."}

    key = f"{level}_scholarships"
    found = [
        _about(row["university_name"], level) for row in _university_rows()
        if row["country"] == "Canada"
    ]
    return {
        "country": "Canada",
        "note": "Scholarships are not guaranteed. We only have data for "
                "Canada.",
        "universities": [
            {"university": u["university"], "scholarships": u[key],
             "conditions": u.get("bachelors_scholarship_conditions", "")}
            for u in found if u.get(key)
        ],
    }


WHAT_IF_FIELDS = (
    "cgpa", "ssc_gpa", "hsc_gpa", "english_test", "english_score",
    "english_lowest", "target_country", "preferred_subject",
)


def check_what_if(profile, **changes):
    """Run the real eligibility check on a copy with some details changed."""

    changes = {
        k: v for k, v in changes.items()
        if k in WHAT_IF_FIELDS and v is not None
    }

    if not profile.get("level"):
        return {"error": "Ask if they want a Bachelor's or a Master's."}

    copy = {**profile, **changes}
    copy.pop("english_plan", None)
    notes = []

    limits = {"cgpa": 4, "ssc_gpa": 5, "hsc_gpa": 5}

    for field, high in limits.items():
        if field in changes and not 0 <= changes[field] <= high:
            return {"error": f"{field} must be between 0 and {high}."}

    if "english_score" in changes and "english_test" not in changes:
        if copy.get("english_test") not in ("IELTS", "PTE", "Duolingo"):
            return {"error": "Ask which English test they mean."}

    if "english_score" in changes and "english_lowest" not in changes:
        if copy["english_test"] != "IELTS":
            return {"error": "Ask what lowest section score to use."}

        copy["english_lowest"] = changes["english_score"] - 0.5
        notes.append(
            f"This assumes no band below {copy['english_lowest']:g}."
        )

    if "target_country" in changes:
        copy["target_country"] = (
            _country(changes["target_country"], {})
            or changes["target_country"]
        )

    main, extra = missing_details(copy)
    missing = [LABELS[f] for f in main if f not in ("full_name", "phone")]
    missing += [
        FOLLOW_UPS[f].format(test=copy.get("english_test"))
        for f in extra if f != "english_plan"
    ]

    if missing:
        return {"cannot_check_yet": True, "still_needed": missing}

    copy.pop("full_name", None)
    status, text = check_eligibility(copy)

    return {
        "this_is_only_a_what_if": True,
        "changed": changes,
        "assumptions": notes,
        "result": status,
        "explanation": text,
    }


def estimate_costs(
    profile, level=None, with_spouse=False, children=0, subject=None,
):
    """Bank/FDR estimate and tuition range for Canada."""

    level = _level(level, profile)

    if level is None:
        return {"error": "Ask if they want a Bachelor's or a Master's."}

    if _country(None, profile) != "Canada":
        return {
            "error": "We only have bank estimates for Canada. A counsellor "
                     "can help with other countries."
        }

    result = {
        "country": "Canada",
        "note": (
            "The bank/FDR amount is Pacific Global's planning estimate, not "
            "an official rule. It is money to show, separate from tuition. "
            "The FDR should have at least six months' maturity."
        ),
    }

    if level == "bachelors":
        result["bank_total"] = f"{FDR_BACHELORS} lakh BDT for the student"

        if with_spouse or children:
            result["family"] = (
                "Our Bachelor's route does not cover taking family. A "
                "counsellor can explain."
            )
    elif children > 1 or (children and not with_spouse):
        result["bank_total"] = (
            f"{FDR_MASTERS} lakh BDT for the student alone. We have no "
            "estimate for this family. A counsellor must confirm."
        )
    else:
        parts = [f"student {FDR_MASTERS} lakh"]
        total = FDR_MASTERS

        if with_spouse:
            parts.append(f"spouse {FDR_SPOUSE} lakh")
            total += FDR_SPOUSE
        if children:
            parts.append(f"child {FDR_CHILD} lakh")
            total += FDR_CHILD

        result["bank_parts"] = parts
        result["bank_total"] = f"{total} lakh BDT"

    subject = (
        subject or profile.get("preferred_subject")
        or profile.get("bachelors_major")
    )
    fees = [
        comparable_fee(r)[0] for r in _programs("Canada", level, subject)
        if comparable_fee(r)[0] is not None
    ]

    if fees:
        result["tuition"] = (
            f"CAD {min(fees):,.0f} to {max(fees):,.0f} per year for "
            f"{subject or 'all subjects'} in our list"
        )

    return result


# -----------------------------------------
# DESCRIPTIONS FOR THE AI
# -----------------------------------------

def _tool(name, description, properties, required=()):
    return {
        "name": name,
        "description": description,
        "parameters_json_schema": {
            "type": "object",
            "properties": properties,
            "required": list(required),
        },
    }


TEXT = {"type": "string"}
NUMBER = {"type": "number"}
YES_NO = {"type": "boolean"}
LEVEL = {"type": "string", "enum": ["bachelors", "masters"]}
COUNTRY = {"type": "string", "enum": DATABASE_COUNTRIES}

DESCRIPTIONS = [
    _tool(
        "search_programs",
        "Find programs and their fees, length, intakes and requirements. "
        "Use it for any question about courses, tuition or budget. Country "
        "and level default to the student's own.",
        {
            "country": COUNTRY,
            "level": LEVEL,
            "subject": {**TEXT, "description": "Such as CSE, MBA, nursing"},
            "university": TEXT,
            "max_fee": {
                **NUMBER,
                "description": (
                    "Highest fee in the country's own currency (CAD, AUD, "
                    "NZD: per year. MYR: whole course). Never convert from "
                    "taka or another currency."
                ),
            },
            "intake": {**TEXT, "description": "Month, such as January"},
            "cheapest_first": YES_NO,
        },
    ),
    _tool(
        "compare_universities",
        "Compare 2 to 4 universities: fees, programs, requirements, city.",
        {
            "universities": {"type": "array", "items": TEXT},
            "level": LEVEL,
            "subject": TEXT,
        },
        ["universities"],
    ),
    _tool(
        "university_info",
        "City, type, ranking and scholarships of one university.",
        {"university": TEXT, "level": LEVEL},
        ["university"],
    ),
    _tool(
        "list_scholarships",
        "Scholarships at Canadian universities.",
        {"level": LEVEL},
    ),
    _tool(
        "check_what_if",
        "Check eligibility if some details were different, such as a higher "
        "IELTS score or another country. Pass only what changes. This does "
        "not change saved details.",
        {
            "cgpa": NUMBER,
            "ssc_gpa": NUMBER,
            "hsc_gpa": NUMBER,
            "english_test": {
                "type": "string", "enum": ["IELTS", "PTE", "Duolingo", "MOI"],
            },
            "english_score": NUMBER,
            "english_lowest": NUMBER,
            "target_country": TEXT,
            "preferred_subject": TEXT,
        },
    ),
    _tool(
        "estimate_costs",
        "Bank statement/FDR estimate for Canada, alone or with family, and "
        "the tuition range.",
        {
            "level": LEVEL,
            "with_spouse": YES_NO,
            "children": {"type": "integer"},
            "subject": TEXT,
        },
    ),
]

TOOLS = {
    "search_programs": search_programs,
    "compare_universities": compare_universities,
    "university_info": university_info,
    "list_scholarships": list_scholarships,
    "check_what_if": check_what_if,
    "estimate_costs": estimate_costs,
}


def run_tool(name, arguments, profile):
    """Run one tool. A mistake is reported to the AI, not to the student."""

    if name not in TOOLS:
        return {"error": f"There is no tool called {name}."}

    try:
        return TOOLS[name](dict(profile), **(arguments or {}))
    except Exception as error:
        print(f"Tool {name} failed:", repr(error))
        return {"error": "This did not work. A counsellor can help."}
