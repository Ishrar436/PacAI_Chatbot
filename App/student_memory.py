
"""Temporary Pac AI chat memory and student profile tracking."""

import re

conversations = {}
student_profiles = {}

REQUIRED_FIELDS = {
    "bachelors": [
        "full_name",
        "phone",
        "ssc_institution",
        "ssc_group",
        "ssc_gpa",
        "ssc_year",
        "hsc_institution",
        "hsc_group",
        "hsc_gpa",
        "hsc_year",
        "english_test",
    ],
    "masters": [
        "full_name",
        "phone",
        "bachelors_institution",
        "bachelors_major",
        "cgpa",
        "graduation_year",
        "english_test",
    ],
}

FIELD_LABELS = {
    "full_name": "full name",
    "phone": "phone number",
    "ssc_institution": "SSC school",
    "ssc_group": "SSC group",
    "ssc_gpa": "SSC GPA",
    "ssc_year": "SSC passing year",
    "hsc_institution": "HSC college",
    "hsc_group": "HSC group",
    "hsc_gpa": "HSC GPA",
    "hsc_year": "HSC passing year",
    "bachelors_institution": "Bachelor's university/college",
    "bachelors_major": "Bachelor's major",
    "cgpa": "Bachelor's CGPA",
    "graduation_year": "Bachelor's graduation year",
    "english_test": "English test or MOI status",
}


def get_history(session_id):
    return conversations.get(session_id, []).copy()


def get_profile(session_id):
    return student_profiles.get(session_id, {}).copy()


def get_missing_fields(session_id):
    profile = get_profile(session_id)
    level = profile.get("level")

    if level not in REQUIRED_FIELDS:
        return ["study level (Bachelor's or Master's)"]

    return [
        FIELD_LABELS[field]
        for field in REQUIRED_FIELDS[level]
        if profile.get(field) in (None, "")
    ]


def _first(text, pattern):
    match = re.search(
        pattern,
        text,
        re.IGNORECASE
    )

    return match.group(1).strip() if match else None


def _clean(value):
    value = re.split(
        r"[,;\n]|\s+\b(?:SSC|HSC|CGPA|IELTS|PTE)\b\s*[:=]",
        value,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]

    return value.strip(" -:;,. ")


def _score(profile, key, text, maximum):
    if text is None:
        return

    try:
        number = float(text)
    except (ValueError, TypeError):
        return

    if 0 <= number <= maximum:
        profile[key] = number


def update_profile(session_id, message):
    text = message.strip()

    profile = student_profiles.setdefault(
        session_id, {}
    )

    if not text:
        return get_profile(session_id)

    lower = text.casefold()

    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip()
    ]

    # -------------------------------------
    # STUDY LEVEL
    # -------------------------------------

    if re.search(
        r"\b(?:master'?s?|msc|m\.sc|mba|postgraduate)\b",
        lower,
    ):
        profile["level"] = "masters"

    elif re.search(
        r"\b(?:bachelor'?s?|undergraduate)\b",
        lower,
    ):
        profile.setdefault("level", "bachelors")

    # -------------------------------------
    # FULL NAME
    # -------------------------------------

    name = _first(
        text,
        r"\b(?:my name is|full name\s*[:=;]|name\s*[:=;])\s*"
        r"([A-Za-z][A-Za-z '\-]{1,60})",
    )

    if not name and profile.get("level") == "masters":
        if len(lines) >= 3:
            first = lines[0]

            if (
                re.fullmatch(
                    r"[A-Za-z][A-Za-z '\-]{1,50}",
                    first,
                )
                and not re.search(
                    r"university|college|institute|masters|moi",
                    first,
                    re.I,
                )
            ):
                name = first

    if name:
        name = _clean(name)

        if (
            2 <= len(name) <= 60
            and len(name.split()) <= 5
        ):
            profile["full_name"] = name

    # -------------------------------------
    # PHONE NUMBER
    # -------------------------------------

    phone = _first(
        text,
        r"(?<!\d)((?:\+?88)?01[3-9]\d{8})(?!\d)",
    )

    if phone:
        profile["phone"] = phone

    # -------------------------------------
    # SSC AND HSC
    # -------------------------------------

    ambiguous_pair = bool(
        re.search(r"\bssc\b", lower)
        and re.search(r"\bhsc\b", lower)
        and re.search(
            r"\bgpa\s*[:=;,\-]?\s*"
            r"\d(?:\.\d+)?\s*(?:and|&)\s*"
            r"\d(?:\.\d+)?",
            lower,
        )
        and len(re.findall(r"\bgpa\b", lower)) == 1
    )

    if ambiguous_pair:
        profile["gpa_clarification_needed"] = True

    for exam in ("ssc", "hsc"):

        for marker in re.finditer(
            rf"\b{exam}\b",
            text,
            re.I,
        ):

            remaining = text[marker.end():]

            next_exam = re.search(
                r"\b(?:ssc|hsc)\b",
                remaining,
                re.I,
            )

            segment = remaining[
                :next_exam.start()
                if next_exam
                else 160
            ][:160]

            # Passing year
            year = _first(
                segment,
                r"\b(20(?:0\d|1\d|2\d|3\d))\b",
            )

            if year:
                profile[f"{exam}_year"] = int(year)

            # GPA
            if not ambiguous_pair:

                score = _first(
                    segment,
                    r"\bgpa\s*[:=;,\-]?\s*"
                    r"([0-5](?:\.\d{1,2})?)\b",
                )

                if score is None:
                    score = _first(
                        segment,
                        r"^\s*(?:[:=;,\-]|te|e|er|is|was)?\s*"
                        r"([0-5](?:\.\d{1,2})?)\b",
                    )

                _score(
                    profile,
                    f"{exam}_gpa",
                    score,
                    5,
                )

            # Group
            group = _first(
                segment,
                r"\b(?:group|background)\s*[:=;,]?\s*"
                r"(science|commerce|humanities|arts|business studies)\b",
            )

            if group:
                profile[f"{exam}_group"] = group.title()

        group = _first(
            text,
            rf"\b{exam}\s+group\s*[:=;,]?\s*"
            r"(science|commerce|humanities|arts|business studies)\b",
        )

        if group:
            profile[f"{exam}_group"] = group.title()

        # School/college
        school_label = (
            "school" if exam == "ssc" else "college"
        )

        school = _first(
            text,
            rf"\b{exam}\s+"
            rf"(?:{school_label}|institution)\s*[:=;]\s*"
            r"([A-Za-z][A-Za-z0-9 &.'\-]{2,75})",
        )

        if school:
            profile[f"{exam}_institution"] = (
                _clean(school)
            )

        # Explicit GPA
        explicit = _first(
            text,
            rf"\b{exam}\s+gpa\s*[:=;,\-]?\s*"
            r"([0-5](?:\.\d{1,2})?)\b",
        )

        _score(
            profile,
            f"{exam}_gpa",
            explicit,
            5,
        )

    if (
        profile.get("ssc_gpa") is not None
        and profile.get("hsc_gpa") is not None
    ):
        profile.pop(
            "gpa_clarification_needed",
            None,
        )

    # -------------------------------------
    # MASTER'S CGPA
    # -------------------------------------

    # Handles:
    # CGPA 2.31
    # CGPA: 2.31
    # CGPA ; 2.31
    # CGPA = 2.31

    cgpa = _first(
        text,
        r"\bcgpa\s*(?:is|was|of)?\s*"
        r"[:=;,\-]?\s*"
        r"([0-4](?:\.\d{1,2})?)\b",
    )

    _score(
        profile,
        "cgpa",
        cgpa,
        4,
    )

    # -------------------------------------
    # GRADUATION YEAR
    # -------------------------------------

    year = _first(
        text,
        r"\b(?:graduated(?:\s+in)?|graduation(?:\s+year)?|"
        r"bachelor'?s?\s+passing\s+year)\b"
        r"[^\d\n]{0,35}"
        r"((?:19\d{2}|20[0-3]\d))\b",
    )

    if not year and profile.get("level") == "masters":
        year = _first(
            text,
            r"\b(?:b\.?sc\.?|bachelor'?s?|degree)\b"
            r"[^\d\n]{0,35}"
            r"((?:19\d{2}|20[0-3]\d))\b",
        )

    if not year and profile.get("level") == "masters":
        for line in lines:
            if re.fullmatch(
                r"(?:19\d{2}|20[0-3]\d)",
                line,
            ):
                year = line
                break

    if year:
        profile["graduation_year"] = int(year)

    # -------------------------------------
    # BACHELOR'S MAJOR
    # -------------------------------------

    major = _first(
        text,
        r"\b(?:bachelor'?s?\s+major|my\s+major|major|"
        r"bachelor'?s?\s+subject)\s*"
        r"(?:is|was)?\s*[:=;]?\s*"
        r"([A-Za-z][A-Za-z &/\-]{1,60})",
    )

    if not major:
        major = _first(
            text,
            r"\b(?:b\.?sc\.?\s+in|degree\s+in|studied\s+in)"
            r"\s+([A-Za-z][A-Za-z &/\-]{1,45})",
        )

    if not major:
        for line in lines:
            if re.fullmatch(
                r"BBA|CSE|EEE|BSc|B\.Sc\.?|MBA|"
                r"Computer Science|Business Administration",
                line,
                re.I,
            ):
                major = line
                break

    if major:
        profile["bachelors_major"] = _clean(major)

    if re.search(
        r"\bB\.?Sc\.?\b|\bBachelor of Science\b",
        text,
        re.I,
    ):
        profile["degree_type"] = "BSc"

    # -------------------------------------
    # BACHELOR'S UNIVERSITY
    # -------------------------------------

    # Institution is extracted independently
    # from the approved MOI list.

    institution = _first(
        text,
        r"\b(?:bachelor'?s?\s+)?"
        r"(?:university|institution|college)"
        r"\s*[:=;]\s*"
        r"([A-Za-z][A-Za-z0-9 &.'\-]{2,75})",
    )

    if not institution and profile.get("level") == "masters":
        institution = _first(
            text,
            r"\bmoi\s+from\s+"
            r"([A-Za-z][A-Za-z0-9 &.'\-]{2,75})",
        )

    if not institution and profile.get("level") == "masters":
        institution = _first(
            text,
            r"\b(?:graduated from|studied at|from)\s+"
            r"([A-Za-z][A-Za-z0-9 &.'\-]{2,75})",
        )

    # Handles a university on its own line
    if not institution and profile.get("level") == "masters":
        institution = _first(
            text,
            r"(?:^|\n)\s*"
            r"([A-Za-z][A-Za-z0-9 &.'\-]{2,75}?"
            r"(?:University|College|Institute))"
            r"\s*(?:\n|$|[-–]\s*MOI)",
        )

    # Handles: National university MOI
    if not institution and profile.get("level") == "masters":
        institution = _first(
            text,
            r"\b([A-Za-z][A-Za-z &.'\-]{1,65}?\s+"
            r"(?:University|College|Institute))"
            r"\s*(?=\s+MOI\b|\s*[-–]\s*MOI\b|"
            r"\s*[.,!?]|$)",
        )

    if institution:
        institution = _clean(institution)

        institution = re.sub(
            r"\s*[-–]\s*MOI\b.*$",
            "",
            institution,
            flags=re.I,
        ).strip()

        if institution:
            profile["bachelors_institution"] = institution

    # -------------------------------------
    # ENGLISH LANGUAGE
    # -------------------------------------

    score_found = False

    for test, ceiling in (
        ("ielts", 9),
        ("pte", 90),
        ("duolingo", 160),
    ):
        score = _first(
            text,
            rf"\b{test}\b\s*"
            r"(?:(?:overall|score|is)\s*)?"
            r"[:=;,\-]?\s*"
            r"(\d{1,3}(?:\.\d{1,2})?)\b",
        )

        if (
            score is not None
            and 0 <= float(score) <= ceiling
        ):
            profile["english_test"] = (
                test.upper()
                if test != "duolingo"
                else "Duolingo"
            )

            profile["english_score"] = float(score)

            score_found = True
            break

    if not score_found:

        no_moi = bool(
            re.search(
                r"\b(?:no|nai|nei|without)\s+moi\b"
                r"|\bmoi\s+(?:nai|nei|no)\b",
                lower,
            )
        )

        has_moi = bool(
            re.search(
                r"\b(?:i\s+(?:have|got)|my|have|got|using|with)"
                r"\s+(?:an?\s+)?moi\b"
                r"|\bmoi\s*(?:[:=]\s*)?"
                r"(?:yes|ache|available|certificate)\b"
                r"|\bmoi\s+from\s+[A-Za-z]"
                r"|\b[A-Za-z][A-Za-z &.'\-]+"
                r"\s*[-–]\s*moi\b",
                lower,
            )
        )

        if (
            has_moi
            and not no_moi
            and "?" not in text
        ):
            profile["english_test"] = "MOI"
            profile.pop("english_score", None)

        elif re.search(
            r"\b(?:no|without|nai|nei|don'?t\s+have)"
            r"\s+(?:any\s+)?"
            r"(?:ielts|pte|duolingo)\b"
            r"|\b(?:ielts|pte|duolingo)\s+"
            r"(?:nai|nei|not\s+taken|haven't\s+taken)\b"
            r"|\benglish(?:\s+test)?\s*[:=;]"
            r"\s*not taken\b",
            lower,
        ):
            profile["english_test"] = "Not taken"
            profile.pop("english_score", None)

    # -------------------------------------
    # AGE
    # -------------------------------------

    age = _first(
        text,
        r"\b(?:age\s*(?:is|:|=|;)?\s*|"
        r"i\s+am\s+|i'm\s+)"
        r"(\d{2})\s*(?:years?\s+old)?\b",
    )

    if (
        age is None
        and profile.get("degree_type") == "BSc"
        and profile.get("graduation_year", 9999) < 2000
    ):
        age = _first(
            text,
            r"^\s*(\d{2})\s*$",
        )

    if (
        age is not None
        and 15 <= int(age) <= 100
    ):
        profile["age"] = int(age)

    # -------------------------------------
    # WORK EXPERIENCE
    # -------------------------------------

    if re.search(
        r"\b(?:no\s+(?:job|work|employment|experience|activities)"
        r"|not\s+working|unemployed"
        r"|i\s+(?:didn't|did\s+not|haven't)\s+work)\b",
        lower,
    ):
        profile["job_experience"] = False

    elif re.search(
        r"\b(?:i\s+(?:work|worked|am\s+working|"
        r"have\s+worked|have\s+a\s+job)"
        r"|employed|working\s+as|worked\s+as"
        r"|job\s+experience\s*[:=;]\s*yes)\b",
        lower,
    ):
        profile["job_experience"] = True

    elif (
        profile.get("level") == "masters"
        and profile.get("graduation_year", 9999) < 2026
    ):

        prior = conversations.get(session_id, [])

        last_reply = (
            prior[-1]["parts"][0]["text"].lower()
            if prior
            else ""
        )

        asked_about_work = any(
            word in last_reply
            for word in (
                "have you worked",
                "been working",
                "other activities",
            )
        )

        if asked_about_work:

            if lower in (
                "yes",
                "yes i did",
                "yes i worked",
            ):
                profile["job_experience"] = True

            elif lower in (
                "no",
                "no i did not",
                "no job",
            ):
                profile["job_experience"] = False

    return get_profile(session_id)


def remember(session_id, student_message, ai_reply):
    # Extract before appending the new AI reply
    update_profile(session_id, student_message)

    history = conversations.setdefault(
        session_id, []
    )

    history.extend([
        {
            "role": "user",
            "parts": [{"text": student_message}],
        },
        {
            "role": "model",
            "parts": [{"text": ai_reply}],
        },
    ])

    conversations[session_id] = history[-20:]


def reset_session(session_id):
    conversations.pop(session_id, None)
    student_profiles.pop(session_id, None)
