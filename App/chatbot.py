"""
Pac AI - conversation flow

1. Ask for every detail in one message.
2. Ask again only for what is missing.
3. Check eligibility with fixed rules (never with AI).
4. Give one clear result, then answer questions.
5. Save the student for the counsellors.

Gemini reads the student's messages and answers questions. For facts it
uses the tools in tools.py, so fees and eligibility come from Python.
"""

import os
import re
import time
from threading import Lock
from typing import Literal, Optional

from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from App import leads
from App.database import search_courses
from App.eligibility import (
    check_bachelors_gpa,
    check_bachelors_hsc_year,
    check_masters_cgpa,
    check_masters_graduation,
    check_moi_institution,
)
from App.student_memory import (
    conversations,
    get_history,
    student_profiles,
    update_profile,
)


# -----------------------------------------
# SETTINGS YOU MAY WANT TO CHANGE
# -----------------------------------------

CONTACT = "01332 555040 or 01791 997788"

# Shown to the student when we ask for their details
NOTICE = (
    "Your details and this chat are saved for our counsellors. "
    "Tell me if you do not want that."
)

# Results shown on the counsellor page
COLLECTING = "Collecting details"
ELIGIBLE = "Eligible"
NEEDS_REVIEW = "Eligible, needs review"
NEEDS_ENGLISH = "Needs English score"
NOT_ELIGIBLE = "Not eligible"
TO_CONFIRM = "Counsellor to confirm"

# Countries that have courses in the Excel database
DATABASE_COUNTRIES = ["Canada", "Australia", "New Zealand", "Malaysia"]

# Offered as an idea only. There is no course data for these.
EXTRA_COUNTRIES = ["Germany"]

# Canada Bachelor's rules from the rulebook: (overall, lowest band)
DIRECT_ENGLISH = {"IELTS": (6.0, 5.5), "PTE": (60, 60)}
PATHWAY_ENGLISH = {"IELTS": (5.5, 5.0), "PTE": (46, 42)}

# Canadian universities where Pacific Global uses MOI
MOI_UNIVERSITIES = (
    "ontario tech",
    "university of victoria",
    "toronto metropolitan",
    "trent",
    "wilfrid laurier",
)

# Bachelor's subjects with no Canada Master's option
EXCLUDED_MAJORS = r"\b(history|islam|islamic|bangla|bengali)\b"

AGENCY_FACTS = f"""
- Pacific Global charges no file-opening fee and no service charge.
  Universities and governments may charge their own fees.
- Canada Master's: 16-24 months, January/September intakes, tuition about
  C$20,000-60,000 depending on the program (some list it per year, some for
  the whole program).
- Canada direct Bachelor's: about 4 years, tuition about C$25,000-45,000 a
  year. Needs SSC and HSC GPA 4.00+, IELTS 6.0 (no band below 5.5) or PTE 60.
- Canada pathway: SSC and HSC GPA 3.25+, IELTS 5.5 (no band below 5.0)
  or PTE 46 (42).
- Bank/FDR estimate for Canada (agency guidance, not an official rule, and
  separate from tuition): Bachelor's 60 lakh BDT; Master's alone 40 lakh;
  with spouse 60 lakh; with spouse and one child 70 lakh.
- MOI can be used for some Master's programs only, never for Bachelor's.
- Students in Canada can usually work up to 24 hours a week off campus
  during term. Current official rules must be checked.
- Office: House 07 (2nd Floor), Road 23/A, Gulshan-01, Dhaka-1212.
- Phone: {CONTACT}. Email: admission.pgnl@gmail.com
"""


# -----------------------------------------
# DETAILS WE COLLECT
# -----------------------------------------

LABELS = {
    "full_name": "Full name",
    "phone": "Phone number",
    "target_country": "Country you want to study in",
    "bachelors_institution": "Bachelor's university or college",
    "bachelors_major": "Bachelor's subject",
    "graduation_year": "Passing year",
    "cgpa": "CGPA (out of 4.00)",
    "activity": "Job or other activity since graduating",
    "ssc_gpa": "SSC GPA",
    "ssc_year": "SSC passing year",
    "ssc_institution": "SSC school",
    "hsc_gpa": "HSC GPA",
    "hsc_year": "HSC passing year",
    "hsc_institution": "HSC college",
    "hsc_group": "HSC group (Science, Commerce or Arts)",
    "a_level_results": "O-Level and A-Level subjects, marks and year",
    "preferred_subject": "Subject you want to study",
    "english_test": (
        "IELTS, PTE or other English test score, with your lowest band "
        "(write \"not taken\" if you have none)"
    ),
}

# Used when only a few details are missing
SHORT_LABELS = {
    "full_name": "your full name",
    "phone": "your phone number",
    "target_country": "the country you want to study in",
    "bachelors_institution": "your Bachelor's university or college name",
    "bachelors_major": "your Bachelor's subject",
    "graduation_year": "your Bachelor's passing year",
    "cgpa": "your CGPA out of 4.00",
    "ssc_gpa": "your SSC GPA",
    "ssc_year": "your SSC passing year",
    "ssc_institution": "your SSC school name",
    "hsc_gpa": "your HSC GPA",
    "hsc_year": "your HSC passing year",
    "hsc_institution": "your HSC college name",
    "hsc_group": "your HSC group",
    "a_level_results": "your O-Level and A-Level subjects, marks and year",
    "preferred_subject": "the subject you want to study",
    "english_test": (
        "your IELTS, PTE or other English test score "
        "(or tell me if you have not taken one)"
    ),
}

# Extra questions that only some students need
FOLLOW_UPS = {
    "activity": (
        "What have you been doing since you graduated? "
        "For example, a job or another course."
    ),
    "english_score": "What is your overall {test} score?",
    "english_lowest": "What is your lowest {test} band or section score?",
    "english_plan": (
        "You have not taken an English test yet. Are you planning to take "
        "IELTS, PTE or another test soon? If yes, in which month?"
    ),
    "degree_years": "Was your Bachelor's degree 3 years or 4 years?",
    "age": "May I know your age?",
    "graduation_month": "In which month did you finish your Bachelor's?",
    "currently_enrolled": (
        "You passed HSC in 2024. Are you studying in a Bachelor's "
        "program in Bangladesh now?"
    ),
}

FORM_ORDER = {
    "masters": [
        "full_name", "phone", "target_country", "bachelors_institution",
        "bachelors_major", "graduation_year", "cgpa", "english_test",
    ],
    "bachelors": [
        "full_name", "phone", "target_country", "ssc_institution", "ssc_gpa",
        "ssc_year", "hsc_institution", "hsc_group", "hsc_gpa", "hsc_year",
        "preferred_subject", "english_test",
    ],
    "english_medium": [
        "full_name", "phone", "target_country", "a_level_results",
        "preferred_subject", "english_test",
    ],
}

# Chats in use now. Saved students are loaded again after a restart.
session_state = {}

# Chats not used for this long are removed from memory
FORGET_AFTER = 6 * 60 * 60

_chat_locks = {}
_last_used = {}
_locks_guard = Lock()


# -----------------------------------------
# GEMINI
# -----------------------------------------

class Details(BaseModel):
    level: Optional[Literal["bachelors", "masters"]] = None
    target_country: Optional[str] = None
    full_name: Optional[str] = None
    phone: Optional[str] = None
    phone_refused: Optional[bool] = None
    bachelors_institution: Optional[str] = None
    bachelors_major: Optional[str] = None
    graduation_year: Optional[int] = None
    graduation_month: Optional[int] = None
    cgpa: Optional[float] = None
    cgpa_scale: Optional[float] = None
    degree_type: Optional[str] = None
    degree_years: Optional[int] = None
    has_worked_or_studied: Optional[bool] = None
    age: Optional[int] = None
    ssc_gpa: Optional[float] = None
    ssc_year: Optional[int] = None
    ssc_institution: Optional[str] = None
    hsc_gpa: Optional[float] = None
    hsc_year: Optional[int] = None
    hsc_institution: Optional[str] = None
    hsc_group: Optional[str] = None
    currently_enrolled: Optional[bool] = None
    english_medium: Optional[bool] = None
    a_level_results: Optional[str] = None
    preferred_subject: Optional[str] = None
    subject_area: Optional[Literal[
        "computing", "business", "engineering",
        "health", "science", "humanities",
    ]] = None
    english_test: Optional[
        Literal["IELTS", "PTE", "Duolingo", "MOI", "Not taken"]
    ] = None
    english_score: Optional[float] = None
    english_lowest: Optional[float] = None
    english_plan: Optional[bool] = None
    test_month: Optional[str] = None
    wants_counsellor: bool = False
    do_not_save: bool = False
    asks_question: bool = False


EXTRACT_PROMPT = """
Read the student's latest message and return only the details it states.
Leave everything else null. Never guess.

The message may be English, Bangla or Banglish, with spelling mistakes,
labels, commas or one detail per line. Use the counsellor's last message to
understand short answers. Example: after "your CGPA out of 4.00", the
message "3.00" means cgpa 3.00.

- level: the degree the student WANTS. MSc/MBA/Master's = masters.
  Already having a Bachelor's does not mean they want a Bachelor's.
- target_country: where they want to study, full English name.
- bachelors_institution: exactly as written, keep short forms like NSU.
- bachelors_major: the completed Bachelor's subject, such as CSE or BBA.
- degree_type: BSc, BA, BBA and so on, only if stated.
- graduation_year: Bachelor's passing year.
- graduation_month: month they finished the Bachelor's, 1 to 12.
- cgpa_scale: only if stated, such as 4 in "3.2/4".
- has_worked_or_studied: what they did since graduating. true for a job,
  business or course, false for nothing. null if not mentioned.
- currently_enrolled: studying in a Bachelor's in Bangladesh now.
- english_medium: true only if they did O-Levels/A-Levels.
- preferred_subject: the subject they want to study next.
- subject_area: the closest area for preferred_subject, or else for
  bachelors_major.
- english_test: "Not taken" if they have no test. MOI only if they say they
  have or will use MOI, not when only asking about it.
- english_lowest: lowest band or section score. If all four scores are
  given, use the smallest. If they say no band below X, use X.
- english_plan: true if they plan to take or retake a test, false if not.
- test_month: the month they plan to take or retake an English test, as
  YYYY-MM. Work out "next month" from today's date. If they give only a
  month, use the next one that comes. null if they do not say when.
- phone_refused: true if they do not want to share a phone number.
- wants_counsellor: true only if they ask to talk to a person or
  counsellor, or ask to be contacted.
- do_not_save: true only if they do not want their details saved or shared,
  or ask to delete them. Not sharing a phone number is only phone_refused.
- asks_question: true only if the student asks something that needs an
  answer. Just saying what they want to study is not a question.
  Switching country, like "what about Germany?", is only target_country.

Imagined or browsing messages do not change the student's details:
- "What if I get IELTS 7?" or "if my CGPA was 3": leave those fields null
  and set asks_question.
- "Show me cheaper data science courses", "compare Trent and Lakehead" or
  "is Malaysia cheaper than Canada?": leave target_country and
  preferred_subject null and set asks_question.
- ssc_* and hsc_*: "SSC Ideal School 4.5 2022" means ssc_institution
  "Ideal School", ssc_gpa 4.5, ssc_year 2022. The same applies to HSC.

Go through the whole message. Return every detail it states, not only the
first few.
"""

ANSWER_PROMPT = """
You are Pac AI, the student counselling assistant of Pacific Global in
Dhaka, Bangladesh.

How to write:
- Reply in short, simple, friendly English, even to Bangla or Banglish.
- Write like a helpful person. No emojis, no headings, no sales talk.
- Do not start with a greeting.
- Answer only what was asked, in a few sentences or a short list.
- Never use tables. To compare, give each university a short list with its
  matching programs, fee, length and requirements.
- If one note applies to every item, say it once, not on every line.

Rules:
- Use the tools for programs, fees, scholarships, comparisons, bank
  estimates and "what if" questions. Never answer these from memory.
- If the tools and the facts below do not have the answer, say so and say
  that a counsellor can confirm.
- Copy fees exactly, with the currency and "per year", "total" or "whole
  course". Say when a yearly fee is an estimate. Never add up, convert or
  rank fees yourself. If the budget is in taka, say you cannot convert it,
  and show the cheapest options in the local currency. For
  Canada, also compare the taka amount with the bank estimate and say
  plainly if it is lower.
- Never say one country is cheaper than another. The fees are in different
  currencies and cover different periods. Give a few fees from each country
  and say that a counsellor can compare the total cost.
- We have no data on living costs, visa chances or jobs. Do not guess.
- When you recommend a program and student_scores_are_enough is false, say
  that their scores are too low for it.
- Never change or contradict the eligibility result below. If there is no
  result yet, do not say whether the student is eligible.
- For a "what if" answer, say "you would be", mention any assumption, and
  make clear that the real result has not changed.
- Never promise admission, a visa, a scholarship or a job.
- If asked about privacy: details and chat are saved for Pacific Global's
  counsellors, and the student can ask not to have them saved.
- Never promise that a counsellor will call, or when.
- Do not ask for personal details. The system does that separately.
"""


def _gemini(contents, **config):
    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is missing from .env")

    # Stop waiting after 20 seconds, so the student is not left hanging
    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=20_000),
    )

    def ask():
        return client.models.generate_content(
            model=os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite"),
            contents=contents,
            config=types.GenerateContentConfig(**config),
        )

    try:
        return ask()
    except errors.ServerError:
        # Gemini is busy for a moment, so try once more
        time.sleep(2)
        return ask()


def read_details(session_id, message):
    """Return the details found in one message."""

    history = get_history(session_id)
    last_reply = history[-1]["parts"][0]["text"] if history else "(none)"

    try:
        result = _gemini(
            f"Counsellor's last message:\n{last_reply}\n\n"
            f"Student's latest message:\n{message}",
            system_instruction=(
                f"{EXTRACT_PROMPT}\nToday is {leads.today():%d %B %Y}."
            ),
            response_mime_type="application/json",
            response_schema=Details,
            temperature=0,
        )
        return Details.model_validate_json(result.text).model_dump(
            exclude_none=True
        )

    except Exception as error:
        # Gemini is down: use the simpler pattern matching instead.
        # Only the error type, because the text can hold student details.
        print(
            "Gemini could not read the message:",
            type(error).__name__, getattr(error, "code", ""),
        )

        return _read_without_gemini(session_id, message)


WHAT_IF = re.compile(
    r"\bwhat if\b|\bif (i|my)\b.{0,20}\b(get|got|had|was|were|is)\b", re.I
)


def _read_without_gemini(session_id, message):
    # "What if I get 7?" must not change the saved score
    if WHAT_IF.search(message):
        return {"asks_question": True}

    before = student_profiles.get(session_id, {}).copy()

    # Work on a copy so nothing is saved before it is checked
    student_profiles["_copy"] = before.copy()
    after = update_profile("_copy", message)
    student_profiles.pop("_copy")

    found = {k: v for k, v in after.items() if before.get(k) != v}

    if "job_experience" in found:
        found["has_worked_or_studied"] = found.pop("job_experience")

    for country in DATABASE_COUNTRIES + EXTRA_COUNTRIES:
        if country.lower() in message.lower():
            found["target_country"] = country

    lowest = re.search(
        r"(?:lowest|below|minimum|min)\D{0,12}(\d+(?:\.\d+)?)",
        message, re.IGNORECASE,
    )

    if lowest:
        found["english_lowest"] = float(lowest.group(1))

    # A CGPA alone on its line, such as 3.40
    number = re.search(r"^\s*([0-4]\.\d{1,2})\s*$", message, re.MULTILINE)

    if (
        number
        and after.get("level") == "masters"
        and after.get("cgpa") is None
    ):
        found["cgpa"] = float(number.group(1))

    found["wants_counsellor"] = bool(re.search(
        r"\b(talk|speak|contact|call)\b.{0,25}"
        r"\b(counsell?or|person|human|someone|agent)\b",
        message, re.IGNORECASE,
    ))
    found["do_not_save"] = bool(re.search(
        r"\b(don'?t|do not|not)\b.{0,15}\b(save|store|share)\b"
        r".{0,20}\b(details|data|information|info|chat)\b"
        r"|\bdelete my\b",
        message, re.IGNORECASE,
    ))
    found["asks_question"] = "?" in message
    return found


MAX_TOOL_ROUNDS = 3
SALAM = re.compile(r"\bass?ala+m|\bsalam\b|সালাম", re.IGNORECASE)


def answer_question(session_id, message, profile, state):
    """Let Gemini use the tools until it can answer the question."""

    # tools.py uses this file, so it is imported here and not at the top
    from App.tools import DESCRIPTIONS, run_tool

    known = {
        k: v for k, v in profile.items() if k not in ("phone", "full_name")
    }
    instructions = (
        f"{ANSWER_PROMPT}\nAgency facts:\n{AGENCY_FACTS}"
        f"\nStudent details: {known}"
        f"\nEligibility result: {state.get('result') or 'not checked yet'}"
    )

    contents = get_history(session_id)
    contents.append({"role": "user", "parts": [{"text": message}]})

    for round_number in range(MAX_TOOL_ROUNDS + 1):
        last_round = round_number == MAX_TOOL_ROUNDS

        result = _gemini(
            contents,
            system_instruction=instructions,
            temperature=0.3,
            tools=[{"function_declarations": DESCRIPTIONS}],
            tool_config={
                "function_calling_config": {
                    "mode": "NONE" if last_round else "AUTO"
                }
            },
        )
        calls = result.function_calls

        if not calls or last_round:
            break

        contents.append(result.candidates[0].content)
        contents.append(types.Content(role="user", parts=[
            types.Part(function_response=types.FunctionResponse(
                id=call.id,
                name=call.name,
                response=run_tool(call.name, call.args, profile),
            ))
            for call in calls
        ]))

    # Return a Salam exactly once, and only if the student gave one
    reply = re.sub(
        r"^\s*(wa\s*['’]?\s*alaikum\W*(as\W*)?s?salam\w*\W*)+", "",
        result.text or "", flags=re.IGNORECASE,
    ).strip()

    if reply and SALAM.search(message):
        reply = f"Wa Alaikum Assalam. {reply}"

    return reply or (
        "Sorry, I could not find that. Could you ask it another way, or "
        f"call our counsellors on {CONTACT}?"
    )


# -----------------------------------------
# SAVE DETAILS
# -----------------------------------------

LIMITS = {
    "cgpa": (0, 4, "your CGPA on a 4.00 scale"),
    "ssc_gpa": (0, 5, "your SSC GPA on a 5.00 scale"),
    "hsc_gpa": (0, 5, "your HSC GPA on a 5.00 scale"),
    "graduation_year": (1960, 2035, "your Bachelor's passing year"),
    "graduation_month": (1, 12, "the month you finished your Bachelor's"),
    "ssc_year": (1960, 2035, "your SSC passing year"),
    "hsc_year": (1960, 2035, "your HSC passing year"),
    "age": (15, 100, "your age"),
}

TEST_MAXIMUM = {"IELTS": 9, "PTE": 90, "Duolingo": 160}


def save_details(profile, found):
    """Save valid details. Return {field: text} for ones to confirm."""

    confirm = {}

    if found.pop("cgpa_scale", 4) != 4 and "cgpa" in found:
        found.pop("cgpa")
        confirm["cgpa"] = LIMITS["cgpa"][2]

    for field, (low, high, text) in LIMITS.items():
        if field in found and not low <= found[field] <= high:
            found.pop(field)
            confirm[field] = text

    if "phone" in found:
        digits = re.sub(r"\D", "", str(found["phone"]))

        if 10 <= len(digits) <= 15:
            found["phone"] = digits
        else:
            found.pop("phone")
            confirm["phone"] = "your phone number (it looks incomplete)"

    if "target_country" in found:
        country = found["target_country"].strip()
        found["target_country"] = {
            "nz": "New Zealand", "au": "Australia", "ca": "Canada",
        }.get(country.lower(), country.title())

    # Keep a test month only if it is real and in the next two years
    if "test_month" in found:
        month, now = str(found["test_month"]), leads.today()

        if (
            re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month)
            and f"{now:%Y-%m}" <= month <= f"{now.year + 2}-{now:%m}"
        ):
            found.setdefault("english_plan", True)
        else:
            found.pop("test_month")

    # A new "yes" or "no" replaces the old month
    if "english_plan" in found:
        if not found["english_plan"]:
            profile.pop("test_month", None)
            found.pop("test_month", None)

    # "IELTS next month" is a plan, not a score
    if (
        found.get("english_plan")
        and found.get("english_test") in TEST_MAXIMUM
        and found.get("english_score") is None
    ):
        found.pop("english_test")

        if profile.get("english_score") is None:
            found["english_test"] = "Not taken"

    # A different test replaces the old score
    test = found.get("english_test")

    if test and test != profile.get("english_test"):
        for field in (
            "english_score", "english_lowest", "english_plan", "test_month",
        ):
            profile.pop(field, None)

    test = test or profile.get("english_test")

    if test in TEST_MAXIMUM:
        # A new overall score needs a new lowest band
        new_score = found.get("english_score")

        if new_score is not None and new_score != profile.get("english_score"):
            profile.pop("english_lowest", None)
            profile.pop("english_plan", None)
            profile.pop("test_month", None)

        for field in ("english_score", "english_lowest"):
            if field in found and not 0 <= found[field] <= TEST_MAXIMUM[test]:
                found.pop(field)
                confirm[field] = f"your {test} score"
    else:
        found.pop("english_score", None)
        found.pop("english_lowest", None)

    profile.update(
        {k: v for k, v in found.items() if v not in (None, "")}
    )

    return confirm


# -----------------------------------------
# WHAT IS STILL MISSING
# -----------------------------------------

def missing_details(profile):
    """Return (main details, extra questions) still needed."""

    level = profile["level"]
    form = (
        "english_medium"
        if level == "bachelors" and profile.get("english_medium")
        else level
    )

    main = [
        field for field in FORM_ORDER[form]
        if profile.get(field) is None
        and not (field == "phone" and profile.get("phone_refused"))
    ]

    extra = []
    test = profile.get("english_test")

    if test in TEST_MAXIMUM:
        if profile.get("english_score") is None:
            extra.append("english_score")
        if profile.get("english_lowest") is None:
            extra.append("english_lowest")

    if test == "Not taken" and profile.get("english_plan") is None:
        extra.append("english_plan")

    if level == "masters":
        college = re.search(
            r"\bcollege\b",
            profile.get("bachelors_institution") or "",
            re.IGNORECASE,
        )

        if college and profile.get("degree_years") is None:
            extra.append("degree_years")

        if profile.get("graduation_year") is not None:
            status = _graduation_check(profile)["status"]

            if status == "ask_job":
                extra.append("activity")
            elif status == "ask_age":
                extra.append("age")
            elif status == "ask_month":
                extra.append("graduation_month")

    elif (
        profile.get("hsc_year") == 2024
        and profile.get("currently_enrolled") is None
    ):
        extra.append("currently_enrolled")

    return main, extra


def _graduation_check(profile):
    return check_masters_graduation(
        graduation_year=profile["graduation_year"],
        graduation_month=profile.get("graduation_month"),
        degree_type=profile.get("degree_type"),
        job_experience=profile.get("has_worked_or_studied"),
        age=profile.get("age"),
    )


def _join(items, word="and"):
    if len(items) < 2:
        return "".join(items)
    return ", ".join(items[:-1]) + f" {word} " + items[-1]


def _first_name(profile):
    return (profile.get("full_name") or "").split(" ")[0]


def _level_name(profile):
    return "Master's" if profile["level"] == "masters" else "Bachelor's"


def first_form(profile, main):
    country = profile.get("target_country")
    place = f" in {country}" if country else ""
    fields = list(main)

    # Asked in the same message, so there is less to ask later
    if (
        profile["level"] == "masters"
        and profile.get("has_worked_or_studied") is None
    ):
        position = len(fields) - ("english_test" in fields)
        fields.insert(position, "activity")

    return (
        f"Sure, I can help you with a {_level_name(profile)}{place}. "
        "Please send me these details in one message:\n\n"
        + "\n".join(f"- {LABELS[field]}" for field in fields)
        + "\n\nI will then check if you are eligible.\n\n"
        + NOTICE
    )


def ask_missing(profile, main, extra, confirm, thank):
    name = _first_name(profile)
    parts = []

    if thank:
        parts.append(f"Thank you, {name}." if name else "Thank you.")

    if confirm:
        texts = list(dict.fromkeys(confirm.values()))
        parts.append(f"Please check and send again {_join(texts)}.")

    # Do not ask twice for something we just asked to confirm
    main = [field for field in main if field not in confirm]
    extra = [field for field in extra if field not in confirm]

    if len(main) > 3:
        parts.append(
            "I still need these details:\n\n"
            + "\n".join(f"- {LABELS[field]}" for field in main)
        )
    elif main:
        also = "also " if thank or confirm else ""
        parts.append(
            f"Could you please {also}share "
            f"{_join([SHORT_LABELS[field] for field in main])}?"
        )

    questions = [
        FOLLOW_UPS[field].format(test=profile.get("english_test"))
        for field in extra
    ]

    text = " ".join(parts)

    if questions:
        text += ("\n\n" if text else "") + "\n".join(questions)

    return text


# -----------------------------------------
# FIND PROGRAMS
# -----------------------------------------

# Short forms that do not appear in course names
SEARCH_WORDS = {
    "cse": "computer science",
    "cs": "computer science",
    "computer science and engineering": "computer science",
    "it": "information technology",
    "eee": "electrical",
    "ece": "electrical",
    "bba": "business administration",
}


def find_programs(profile, country=None):
    """Programs for the student's subject, closest matches first."""

    country = country or profile["target_country"]
    subject = (
        profile.get("preferred_subject")
        or profile.get("bachelors_major")
        or ""
    ).strip()

    searches = [
        SEARCH_WORDS.get(subject.lower()),
        subject,
        profile.get("subject_area"),
    ]

    programs = {}

    for words in searches:
        if words:
            for row in search_courses(
                country, profile["level"], words, limit=500
            ):
                programs.setdefault(row["course_id"], row)

    return list(programs.values())


def _clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def describe(row):
    details = [
        _clean(row.get("duration")),
        f"tuition {_clean(row['tuition_quote'])}"
        if row.get("tuition_quote") else "",
        f"intake {_clean(row['intakes']).replace(';', ',')}"
        if row.get("intakes") else "",
    ]
    details = ", ".join(d for d in details if d)

    return (
        f"- {_clean(row['course_name'])}, {_clean(row['university_name'])}"
        + (f" ({details})" if details else "")
    )


def shortlist(programs, limit=5):
    """Show different universities first."""

    chosen, seen = [], set()

    for row in programs:
        if row["university_name"] not in seen:
            seen.add(row["university_name"])
            chosen.append(row)

    chosen += [row for row in programs if row not in chosen]
    return "\n".join(describe(row) for row in chosen[:limit])


# -----------------------------------------
# ELIGIBILITY
# -----------------------------------------

def other_countries(profile):
    """Other countries that have courses in the student's subject."""

    current = profile["target_country"]
    matches = [
        country for country in DATABASE_COUNTRIES
        if country != current and find_programs(profile, country)
    ]
    extra = [c for c in EXTRA_COUNTRIES if c != current]

    return (
        f"You may try {_join(matches + extra, 'or')} instead. "
        "A counsellor would need to confirm the requirements there. "
        "Which country would you like to look at?"
    )


def _score_text(profile):
    return (
        f"{profile['english_test']} {profile['english_score']:g} "
        f"(lowest {profile['english_lowest']:g})"
    )


def _not_eligible(profile, reasons):
    name = _first_name(profile)

    return NOT_ELIGIBLE, (
        f"Thank you{', ' + name if name else ''}. I checked your details. "
        f"Sorry, you are not eligible for a {_level_name(profile)} in "
        f"{profile['target_country']} through Pacific Global.\n\n"
        + "\n".join(f"- {reason}" for reason in reasons)
        + "\n\nThis is based on our agency's rules. It does not mean every "
        "university would refuse you.\n\n"
        + other_countries(profile)
    )


def _no_test(profile, needed):
    text = (
        "Thank you. Your academic results are fine for a "
        f"{_level_name(profile)} in {profile['target_country']}, but you "
        f"need an English test before you can apply.\n\n{needed}\n\n"
    )

    if profile.get("english_plan"):
        return NEEDS_ENGLISH, text + (
            "It is good that you are planning to take one. Send me your "
            "score when you get it and I will check again. What would you "
            "like to know in the meantime?"
        )

    return NEEDS_ENGLISH, text + (
        "Without a test we cannot move forward, so please think about "
        "booking one. I can still answer your questions."
    )


def _plan_question(profile, question):
    """Ask about a new test, or react if the student already answered."""

    plan = profile.get("english_plan")

    if plan is None:
        return f"{question} If yes, in which month?"

    if plan:
        return (
            "It is good that you are planning a test. Send me your new "
            "score when you get it and I will check again."
        )

    return (
        "Without the required score we cannot move forward. I can still "
        "answer your questions."
    )


def _eligible(profile, met, programs, reviews, route=""):
    name = _first_name(profile)

    text = (
        f"Good news{', ' + name if name else ''}. You are eligible to "
        f"apply for a {_level_name(profile)} in "
        f"{profile['target_country']}{route}.\n\n{met}\n\n"
    )

    if programs:
        text += (
            "Here are some programs that match your subject:\n\n"
            f"{shortlist(programs)}\n\n"
        )
    else:
        text += (
            "I could not find your exact subject in our list, so a "
            "counsellor can help you choose a program.\n\n"
        )

    if reviews:
        text += "Please note: " + " ".join(reviews) + "\n\n"

    status = NEEDS_REVIEW if reviews else ELIGIBLE

    return status, text + (
        "This is a first check. The university makes the final decision, "
        "and fees can change.\n\n"
        "What would you like to know? You can ask about tuition, "
        "intakes or the bank statement. To talk to a "
        f"counsellor, call {CONTACT}."
    )


def check_eligibility(profile):
    """Return (status for counsellors, message for the student)."""

    if profile["target_country"] != "Canada":
        return _other_country_result(profile)

    if profile["level"] == "masters":
        return _canada_masters(profile)

    return _canada_bachelors(profile)


def _other_country_result(profile):
    country = profile["target_country"]

    if country not in DATABASE_COUNTRIES:
        return TO_CONFIRM, (
            f"Thank you. I do not have {country} courses in my list, so I "
            f"cannot check your eligibility there. Please call {CONTACT} and "
            "a counsellor will guide you.\n\nI can show you courses in "
            f"{_join(DATABASE_COUNTRIES, 'or')} if you like."
        )

    programs = find_programs(profile)
    text = (
        f"Thank you. I have your details for {country}. "
        "I do not have the exact result and English requirements for these "
        "universities, so a counsellor must confirm your eligibility. "
        f"You can call {CONTACT}.\n\n"
    )

    if profile["english_test"] == "Not taken":
        text += (
            "You will most likely need an English test such as IELTS or "
            "PTE, so it is better to plan for one now.\n\n"
        )

    if programs:
        text += (
            f"These programs match your subject:\n\n{shortlist(programs)}\n\n"
        )
    else:
        text += "I could not find your subject in our list there.\n\n"

    return TO_CONFIRM, text + "What would you like to know about them?"


def _canada_masters(profile):
    cgpa = profile["cgpa"]
    reasons = []

    if check_masters_cgpa(cgpa)["status"] == "not_eligible":
        reasons.append(
            f"Your CGPA is {cgpa:.2f}. We need at least 2.80 out of 4.00."
        )

    if profile.get("degree_years") == 3:
        reasons.append(
            "Your Bachelor's is 3 years. We need a 4-year degree. A 2-year "
            "Master's in Bangladesh first could help."
        )

    if re.search(EXCLUDED_MAJORS, profile["bachelors_major"], re.IGNORECASE):
        reasons.append(
            "We do not have a Master's in Canada that suits a "
            f"{profile['bachelors_major']} background."
        )

    if reasons:
        return _not_eligible(profile, reasons)

    matched = find_programs(profile)
    pool = matched or search_courses("Canada", "masters", "", limit=500)
    academic = [r for r in pool if cgpa >= float(r["typical_min_cgpa"])]

    if not academic:
        lowest = min(float(r["typical_min_cgpa"]) for r in pool)
        return _not_eligible(profile, [
            f"Your CGPA is {cgpa:.2f}. Programs in your subject need at "
            f"least {lowest:.2f}."
        ])

    reviews = []

    if _graduation_check(profile)["status"] in ("gap_review", "age_review"):
        reviews.append(
            "A counsellor needs to look at the time since your "
            "graduation before you apply."
        )

    test = profile["english_test"]
    overall, lowest = min(
        (float(r["ielts_overall"]), float(r["ielts_min_band"]))
        for r in academic
    )
    ielts_needed = f"IELTS {overall:g} with no band below {lowest:g}"

    if test == "Not taken":
        return _no_test(
            profile,
            f"Programs in your subject need at least {ielts_needed}. Many "
            "also accept PTE or Duolingo.",
        )

    if test == "MOI":
        moi = check_moi_institution(profile["bachelors_institution"])
        listed = moi["status"] == "agency_listed"
        programs = [
            r for r in academic
            if any(u in r["university_name"].lower()
                   for u in MOI_UNIVERSITIES)
            and "ielts-only" not in str(r.get("english_notes")).lower()
        ]

        if not listed or not programs:
            why = (
                "the universities where we use MOI have no program in "
                "your subject"
                if listed else
                f"{profile['bachelors_institution']} is not on our approved "
                "MOI list"
            )
            return NEEDS_ENGLISH, (
                f"Thank you. Your CGPA of {cgpa:.2f} is fine for Canada, but "
                f"we cannot use your MOI because {why}.\n\nYou need an "
                "English test. Programs in your subject need at least "
                f"{ielts_needed}. "
                + _plan_question(
                    profile, "Are you planning to take IELTS or PTE?"
                )
            )

        reviews.append(
            "Each university decides whether to accept MOI, so we must "
            "confirm it for the program you choose."
        )
        met = (
            f"Your CGPA of {cgpa:.2f} is enough and "
            f"{moi['institution']} is on our MOI list."
        )
        return _eligible(
            profile, met, programs if matched else [], reviews
        )

    overall_column, lowest_column = {
        "IELTS": ("ielts_overall", "ielts_min_band"),
        "PTE": ("pte_overall", "pte_min_communicative"),
        "Duolingo": ("duolingo_overall", "duolingo_min_subscore"),
    }[test]

    accepting = [
        (float(r[overall_column]), float(r[lowest_column]), r)
        for r in academic if r.get(overall_column) and r.get(lowest_column)
    ]

    if not accepting:
        return NEEDS_ENGLISH, (
            "Thank you. Your CGPA is fine, but the programs in your "
            f"subject do not accept {test}. You need {ielts_needed}. "
            + _plan_question(profile, "Are you planning to take IELTS?")
        )

    programs = [
        r for overall, lowest, r in accepting
        if profile["english_score"] >= overall
        and profile["english_lowest"] >= lowest
    ]

    if not programs:
        overall, lowest = min(item[:2] for item in accepting)
        return NEEDS_ENGLISH, (
            f"Thank you. Your CGPA of {cgpa:.2f} is fine for Canada, but "
            f"your {_score_text(profile)} is below the requirement.\n\n"
            f"Programs in your subject need at least {test} {overall:g} with "
            f"no score below {lowest:g}. You would need to take the test "
            "again. "
            + _plan_question(profile, "Are you planning to retake it?")
        )

    met = (
        f"Your CGPA of {cgpa:.2f} and {_score_text(profile)} meet the "
        "requirements."
    )
    return _eligible(profile, met, programs if matched else [], reviews)


def _english_rule(rule):
    return (
        f"IELTS {rule['IELTS'][0]:g} with no band below "
        f"{rule['IELTS'][1]:g}, or PTE {rule['PTE'][0]:g} with no "
        f"section below {rule['PTE'][1]:g}"
    )


def _passes(profile, rule):
    overall, lowest = rule[profile["english_test"]]
    return (
        profile["english_score"] >= overall
        and profile["english_lowest"] >= lowest
    )


def _canada_bachelors(profile):
    if profile.get("english_medium"):
        return TO_CONFIRM, (
            "Thank you, I have your details. O-Level and A-Level results "
            "need to be checked subject by subject, so a counsellor must "
            f"confirm your eligibility. Please call {CONTACT}.\n\n"
            "What would you like to know in the meantime?"
        )

    ssc, hsc = profile["ssc_gpa"], profile["hsc_gpa"]
    reasons = []

    if check_bachelors_gpa(ssc, hsc)["status"] == "not_eligible":
        reasons.append(
            f"Your GPA is SSC {ssc:.2f} and HSC {hsc:.2f}. We need at "
            "least 3.25 in both."
        )

    year = check_bachelors_hsc_year(profile["hsc_year"])["status"]

    if year == "not_eligible":
        reasons.append(
            f"You passed HSC in {profile['hsc_year']}. We can only take "
            "students who passed in 2024 or later."
        )

    if reasons:
        return _not_eligible(profile, reasons)

    reviews = []

    if year == "review_required" and profile.get("currently_enrolled"):
        reviews.append(
            "You are already studying in a Bachelor's program in "
            "Bangladesh, so a counsellor needs to review your case "
            "before you apply."
        )

    good_gpa = min(ssc, hsc) >= 4
    test = profile["english_test"]
    needed = _english_rule(DIRECT_ENGLISH if good_gpa else PATHWAY_ENGLISH)

    if test == "Not taken":
        return _no_test(profile, f"You need {needed}.")

    if test not in DIRECT_ENGLISH:
        return NEEDS_ENGLISH, (
            f"Thank you. Your GPA is fine, but we cannot use {test} "
            f"for a Bachelor's in Canada. You need {needed}. "
            + _plan_question(
                profile, "Are you planning to take one of them?"
            )
        )

    if not _passes(profile, PATHWAY_ENGLISH):
        return NEEDS_ENGLISH, (
            "Thank you. Your GPA is fine for Canada, but your "
            f"{_score_text(profile)} is below the requirement.\n\nYou need "
            f"{needed}. You would need to take the test again. "
            + _plan_question(profile, "Are you planning to retake it?")
        )

    direct = good_gpa and _passes(profile, DIRECT_ENGLISH)
    programs = [
        r for r in find_programs(profile)
        if (r["route_review"] == "Pathway") != direct
    ]

    if direct:
        route = " by direct entry"
    elif min(ssc, hsc) >= 3.5:
        route = " through a pathway (International Year One)"
    else:
        route = " through a pathway (Foundation year)"

    met = (
        f"Your GPA (SSC {ssc:.2f}, HSC {hsc:.2f}) and "
        f"{_score_text(profile)} meet our requirements for this route."
    )

    if good_gpa and not direct:
        met += f" For direct entry you would need {needed}."

    return _eligible(profile, met, programs, reviews, route)


# -----------------------------------------
# MAIN CONVERSATION
# -----------------------------------------

# A change in any of these means we check again
RESULT_FIELDS = (
    "level", "target_country", "bachelors_institution", "bachelors_major",
    "graduation_year", "graduation_month", "cgpa", "degree_years",
    "has_worked_or_studied", "ssc_gpa", "hsc_gpa", "hsc_year", "currently_enrolled",
    "english_medium", "a_level_results", "preferred_subject",
    "english_test", "english_score", "english_lowest", "english_plan",
)


def _ask_for_counsellor(profile, state):
    if state.get("do_not_save"):
        return (
            "I am not saving your details, so please contact our "
            f"counsellors directly on {CONTACT}."
        )

    state["wants_counsellor"] = True
    state["asked_at"] = leads.utc_now()
    text = (
        "Sure. I have marked your chat for our counsellors. "
        f"You can also call them on {CONTACT}."
    )
    missing = [
        SHORT_LABELS[field] for field in ("full_name", "phone")
        if not profile.get(field)
        and not (field == "phone" and profile.get("phone_refused"))
    ]

    if missing:
        text += (
            f"\n\nCould you please share {_join(missing)}, "
            "so they can reach you?"
        )

    return text


def _create_reply(session_id, message, profile, state):
    found = read_details(session_id, message)
    asks = found.pop("asks_question", False)
    wants_counsellor = found.pop("wants_counsellor", False)
    do_not_save = found.pop("do_not_save", False)

    # Imagining or browsing must not change what the student told us
    if asks and WHAT_IF.search(message):
        found = {}
    elif asks and state.get("key"):
        found.pop("preferred_subject", None)
        found.pop("subject_area", None)

    confirm = save_details(profile, found)

    if do_not_save:
        state["do_not_save"] = True
        state["wants_counsellor"] = False
        return (
            "Okay, I will not save your details, and I have removed anything "
            "saved from this chat. You can still ask me questions here. To "
            f"talk to a counsellor, call {CONTACT}."
        ), False

    if wants_counsellor:
        return _ask_for_counsellor(profile, state), False

    def answer():
        return answer_question(session_id, message, profile, state)

    # We need the study level first
    if profile.get("level") not in FORM_ORDER:
        question = (
            "Are you planning a Bachelor's or a Master's, and in which "
            "country?"
        )

        if asks:
            return f"{answer()}\n\n{question}", False

        if get_history(session_id):
            return question, False

        hello = (
            "Wa Alaikum Assalam." if SALAM.search(message) else "Hello."
        )
        return f"{hello} {question}", False

    main, extra = missing_details(profile)

    # Something is missing or needs to be confirmed
    if main or extra or confirm:
        if state.get("form_sent") or not main:
            thank = bool(found) and not asks
            reply = ask_missing(profile, main, extra, confirm, thank)
        else:
            reply = first_form(profile, main)

        if asks:
            reply = f"{answer()}\n\n{reply}"

        state["form_sent"] = True

        if main or extra:
            # Check again once everything is here
            state["status"] = COLLECTING
            state.pop("key", None)

        return reply, False

    # Everything is here: check once, and again only if details change
    key = [profile.get(field) for field in RESULT_FIELDS]

    if key != state.get("key"):
        state["status"], state["result"] = check_eligibility(profile)
        state["key"] = key
        reply = state["result"]

        # They changed a detail and asked something in the same message
        if asks:
            try:
                reply += f"\n\n{answer()}"
            except Exception as error:
                print("Could not add the answer:", repr(error)[:200])

        return reply, True

    return answer(), True


def _open_session(session_id):
    """Use the chat in memory, or load a saved one after a restart."""

    if session_id not in session_state:
        saved = None

        try:
            if leads.must_not_save(session_id):
                saved = {}, {"do_not_save": True, "removed": True}, []
            else:
                saved = leads.load_student(session_id)
        except Exception as error:
            print("Could not load a saved chat:", repr(error))

        profile, state, history = saved or ({}, {}, [])
        student_profiles[session_id] = profile
        session_state[session_id] = state
        conversations[session_id] = history

    return student_profiles[session_id], session_state[session_id]


def _save_session(session_id, profile, state):
    """
    Save the student once we know something about them.

    Return False if the database did not work.
    """

    try:
        if state.get("do_not_save"):
            if not state.get("removed"):
                leads.stop_saving(session_id)
                state["removed"] = True

            return True

        useful = set(profile) - {"level", "target_country", "subject_area"}

        if useful or state.get("wants_counsellor"):
            leads.save_student(
                session_id, profile, state, conversations[session_id]
            )

        return True

    except Exception as error:
        # The student should still get a reply
        print("STUDENT NOT SAVED:", repr(error))
        return False


def forget_session(session_id):
    """Remove a chat from memory, after a counsellor deletes it."""

    for store in (student_profiles, session_state, conversations):
        store.pop(session_id, None)


def _chat_lock(session_id):
    """One lock for each chat. Also removes old chats from memory."""

    now = time.monotonic()

    with _locks_guard:
        for old, used in list(_last_used.items()):
            if now - used > FORGET_AFTER and not _chat_locks[old].locked():
                forget_session(old)
                del _last_used[old], _chat_locks[old]

        _last_used[session_id] = now
        return _chat_locks.setdefault(session_id, Lock())


def handle_message(session_id, message):
    """Return the reply and whether the profile is complete."""

    # Two messages sent quickly in one chat are answered one after the other
    with _chat_lock(session_id):
        return _handle_message(session_id, message)


def _handle_message(session_id, message):
    profile, state = _open_session(session_id)
    asked_before = state.get("asked_at")
    reply, complete = _create_reply(session_id, message, profile, state)

    history = conversations.setdefault(session_id, [])
    history.append({"role": "user", "parts": [{"text": message}]})
    history.append({"role": "model", "parts": [{"text": reply}]})
    conversations[session_id] = history[-20:]

    saved = _save_session(session_id, profile, state)

    # Never promise something that did not happen
    if not saved and state.get("do_not_save"):
        reply = (
            "I will not save anything new, but I could not remove your "
            f"earlier details just now. Please call {CONTACT} and we will "
            "delete them."
        )
    elif not saved and state.get("asked_at") != asked_before:
        reply = (
            "Sorry, I could not pass your chat to our counsellors just now. "
            f"Please call them on {CONTACT}."
        )
        state["wants_counsellor"] = bool(asked_before)
        state["asked_at"] = asked_before

    return reply, complete


# -----------------------------------------
# COMING BACK TO A CHAT
# -----------------------------------------

WELCOME_BACK = {
    COLLECTING: "You can send the details that are still missing.",
    NEEDS_ENGLISH: (
        "If you have a new English score, send me the test name, your "
        "overall score and your lowest score."
    ),
}


def saved_chat(session_id):
    """
    What the chat page needs to continue an earlier chat.

    status is "saved", "private" (the student asked us not to save it) or
    "none".
    """

    if leads.must_not_save(session_id):
        return {"status": "private"}

    found = leads.load_student(session_id, messages=200)

    if found:
        profile, state, history = found
    elif session_id in conversations:
        # Only the level or country is known, so it is not saved yet
        profile = student_profiles.get(session_id, {})
        state = session_state.get(session_id, {})
        history = get_history(session_id)
    else:
        return {"status": "none"}

    name = _first_name(profile)

    return {
        "status": "saved",
        "name": name,
        "welcome": (
            f"Welcome back{', ' + name if name else ''}. "
            + WELCOME_BACK.get(
                state.get("status"),
                "Has anything changed, or what would you like to know?",
            )
        ),
        "messages": [
            {
                "role": m["role"],
                "text": m["parts"][0]["text"],
                "time": m.get("time"),
            }
            for m in history
        ],
    }
