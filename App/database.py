
from pathlib import Path
from functools import lru_cache
import re

from openpyxl import load_workbook


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "Data"


# =========================================
# EXISTING CANADIAN DATABASES
# =========================================

FILES = {
    "masters": (
        "Pac_Canada_Masters_Programs_From_HTML.xlsx",
        "Master's Programs",
    ),
    "bachelors": (
        "Pac_Canada_Bachelors_Tuition_Scholarships_2026_2027.xlsx",
        "Bachelor Programs",
    ),
    "universities": (
        "Pac_Canada_University_Details_From_HTML.xlsx",
        "University Directory",
    ),
    "pathways": (
        "Pac_Canada_Pathway_Stage1_Stage2_Database.xlsx",
        "Pathway Catalog",
    ),
    "moi": (
        "Pac_Bangladesh_MOI_Universities_Masters.xlsx",
        "Bangladesh MOI List",
    ),
}


MASTER_DATABASE = (
    DATA_DIR / "Pac_Master_Course_Database.xlsx"
)


# =========================================
# EXCEL READER
# =========================================

def _read_sheet(file_path, sheet_name):

    if not file_path.exists():
        raise FileNotFoundError(
            f"Missing Excel file: {file_path}"
        )

    workbook = load_workbook(
        file_path,
        read_only=True,
        data_only=True
    )

    try:

        if sheet_name not in workbook.sheetnames:
            raise KeyError(
                f"Missing worksheet: {sheet_name} "
                f"in {file_path.name}"
            )

        rows = workbook[sheet_name].iter_rows(
            values_only=True
        )

        headers = [
            str(v).strip() if v is not None else ""
            for v in next(rows)
        ]

        return [
            {
                key: value
                for key, value in zip(headers, row)
                if key
            }
            for row in rows
            if any(v is not None for v in row)
        ]

    finally:
        workbook.close()


# =========================================
# LEGACY DATABASE SUPPORT
# =========================================

@lru_cache(maxsize=1)
def load_data():

    return {
        category: _read_sheet(
            DATA_DIR / filename,
            sheet_name
        )
        for category, (filename, sheet_name)
        in FILES.items()
    }


def get_data_summary():

    return {
        key: len(rows)
        for key, rows in load_data().items()
    }


def search_programs(level, subject, limit=5):

    if level not in ("masters", "bachelors"):
        raise ValueError(
            "Level must be 'masters' or 'bachelors'."
        )

    query = subject.strip().lower()

    if not query or limit <= 0:
        return []

    if level == "masters":

        fields = [
            "Course Name (as listed)",
            "Primary Category",
            "Subject Tags"
        ]

    else:

        fields = [
            "Bachelor program / major",
            "Faculty / subject area"
        ]

    return [
        row
        for row in load_data()[level]
        if query in " ".join(
            str(row.get(f) or "")
            for f in fields
        ).lower()
    ][:limit]


# =========================================
# INTERNATIONAL MASTER DATABASE
# =========================================

@lru_cache(maxsize=1)
def load_master_courses():

    rows = _read_sheet(
        MASTER_DATABASE,
        "Courses"
    )

    required = {
        "course_id",
        "country",
        "degree",
        "course_name",
        "subject",
        "university_name"
    }

    if not rows or not required.issubset(rows[0]):
        raise ValueError(
            "Master course database is empty "
            "or has missing columns."
        )

    return [
        row for row in rows
        if row.get("course_id")
    ]


def get_master_summary():

    summary = {}

    for course in load_master_courses():

        country = course["country"]

        summary.setdefault(
            country,
            {
                "bachelors": 0,
                "masters": 0
            }
        )

        summary[country][course["degree"]] += 1

    return summary


# =========================================
# INTELLIGENT ACADEMIC SUBJECT MATCHING
# =========================================

SUBJECT_GROUPS = {

    # COMPUTER SCIENCE AND IT

    "computing": {

        "aliases": (
            "cse",
            "bsc in cse",
            "bsc cse",
            "computer science and engineering",
            "computer science engineering",
            "it",
            "ict",
            "cs",
            "software engineering",
            "computer science",
        ),

        "categories": (
            "it",
            "computing",
            "computing and it",
        ),

        "terms": (
            "computer science",
            "computing",
            "computational science",
            "computer engineering",
            "information technology",
            "information systems",
            "software",
            "artificial intelligence",
            "ai",
            "data science",
            "data analytics",
            "big data",
            "cyber security",
            "cybersecurity",
            "information security",
            "informatics",
            "data architecture",
            "business analytics",
        ),
    },

    # BUSINESS AND MANAGEMENT

    "business": {

        "aliases": (
            "bba",
            "mba",
            "bcom",
            "bachelor of business administration",
            "commerce",
            "management",
        ),

        "categories": (
            "business",
            "business and finance",
            "business and management",
        ),

        "terms": (
            "business",
            "management",
            "finance",
            "accounting",
            "marketing",
            "commerce",
            "economics",
            "supply chain",
            "human resources",
            "mba",
            "entrepreneurship",
        ),
    },

    # ENGINEERING

    "engineering": {

        "aliases": (
            "eee",
            "ece",
            "electrical and electronic engineering",
            "electrical and electronics engineering",
            "civil engineering",
            "mechanical engineering",
            "beng",
        ),

        "categories": (
            "engineering",
            "engineering and built environment",
        ),

        "terms": (
            "engineering",
            "electrical",
            "electronics",
            "mechanical",
            "civil",
            "mechatronics",
            "construction",
        ),
    },

    # MEDICAL AND HEALTH SCIENCES

    "health": {

        "aliases": (
            "mbbs",
            "bds",
            "nursing",
            "pharmacy",
            "medicine",
            "medical",
        ),

        "categories": (
            "health",
            "health sciences",
            "health and life sciences",
            "health and medical sciences",
        ),

        "terms": (
            "public health",
            "health science",
            "health sciences",
            "biomedical",
            "medical",
            "medicine",
            "nursing",
            "pharmacy",
            "clinical",
            "biotechnology",
            "health care",
            "healthcare",
        ),
    },

    # SCIENCE

    "science": {

        "aliases": (
            "bsc",
            "natural science",
            "natural sciences",
            "physics",
            "chemistry",
            "biology",
            "mathematics",
        ),

        "categories": (
            "natural and applied sciences",
            "science and other",
            "science and environment",
        ),

        "terms": (
            "physics",
            "chemistry",
            "biology",
            "mathematics",
            "environment",
            "biotechnology",
            "food science",
        ),
    },

    # HUMANITIES AND SOCIAL SCIENCES

    "humanities": {

        "aliases": (
            "arts",
            "english",
            "social science",
            "social sciences",
            "sociology",
            "education",
        ),

        "categories": (
            "social sciences",
            "education",
            "environment and social sciences",
            "law and social sciences",
        ),

        "terms": (
            "education",
            "english",
            "communication",
            "social work",
            "social science",
            "social justice",
            "sociology",
            "psychology",
            "public policy",
            "international relations",
        ),
    },
}


# =========================================
# TEXT NORMALIZATION
# =========================================

def _normalize(value):

    text = str(value or "").casefold()

    text = text.replace("&", " and ")

    return re.sub(
        r"[^a-z0-9]+",
        " ",
        text
    ).strip()


def _contains(text, keyword):

    return (
        bool(keyword)
        and f" {keyword} " in f" {text} "
    )


# =========================================
# SMART INTERNATIONAL COURSE SEARCH
# =========================================

def search_courses(
    country,
    level,
    subject="",
    limit=10,
    include_online=False
):

    country = _normalize(country)
    level = _normalize(level)
    query = _normalize(subject)

    # Country abbreviations

    country = {
        "nz": "new zealand",
        "au": "australia",
        "ca": "canada",
        "my": "malaysia",
    }.get(country, country)

    # Degree variations

    level = {
        "master": "masters",
        "master s": "masters",
        "bachelor": "bachelors",
        "bachelor s": "bachelors",
    }.get(level, level)

    if level not in ("bachelors", "masters"):

        raise ValueError(
            "Level must be 'bachelors' or 'masters'."
        )

    if limit <= 0:
        return []

    # Identify the student's academic background

    group = next(
        (
            info
            for key, info in SUBJECT_GROUPS.items()
            if query == key
            or query in info["aliases"]
        ),
        None
    )

    results = []

    for course in load_master_courses():

        # Country filter

        if _normalize(
            course.get("country")
        ) != country:
            continue

        # Degree filter

        if _normalize(
            course.get("degree")
        ) != level:
            continue

        name = _normalize(
            course.get("course_name")
        )

        category = _normalize(
            course.get("subject")
        )

        original = _normalize(
            course.get("original_course_title")
        )

        # Exclude known online listings by default

        if not include_online and (
            _contains(name, "online")
            or _contains(original, "online")
        ):
            continue

        score = 0

        if query:

            # Exact subject matching

            exact_name = _contains(
                name,
                query
            )

            exact_category = _contains(
                category,
                query
            )

            # Match related academic categories

            category_match = bool(
                group
                and category in group["categories"]
            )

            # Match related course names

            term_matches = (
                sum(
                    _contains(name, term)
                    for term in group["terms"]
                )
                if group
                else 0
            )

            if not (
                exact_name
                or exact_category
                or category_match
                or term_matches
            ):
                continue

            # Rank relevant courses

            score = (
                30 * exact_name
                + 15 * exact_category
                + 20 * category_match
                + 5 * term_matches
            )

        results.append(
            (score, course)
        )

    # Highest relevance first

    results.sort(
        key=lambda item: (
            -item[0],
            str(
                item[1].get("course_name") or ""
            ).casefold(),
            str(
                item[1].get("university_name") or ""
            ).casefold()
        )
    )

    return [
        course
        for _, course in results[:limit]
    ]
