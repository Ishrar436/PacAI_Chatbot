
"""Pac AI - FastAPI, Gemini, student profiles, and early agency screening."""

from App.chatbot import handle_message
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from App.student_memory import (
    get_history,
    get_missing_fields,
    get_profile,
    remember,
    update_profile,
)

from App.eligibility import (
    check_bachelors_gpa,
    check_bachelors_hsc_year,
    check_masters_cgpa,
    check_masters_graduation,
    check_moi_institution,
)


# -----------------------------------------
# CONFIGURATION
# -----------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

MODEL = os.getenv(
    "GEMINI_MODEL",
    "gemini-3.1-flash-lite",
)

app = FastAPI(
    title="Pac AI Student Counselling"
)

# Temporary storage - cleared on restart
completed_sessions = set()


# -----------------------------------------
# SYSTEM PROMPT
# -----------------------------------------

SYSTEM_PROMPT = """
You are Pac AI, a friendly academic counselling assistant
for Pacific Global in Bangladesh.

Communication:
- Understand English, Bangla, Banglish, slang and spelling errors.
- Always reply in short, simple English.
- Say Wa Alaikum Assalam only when the student gives Salam.
- Answer student questions before asking unrelated follow-ups.
- Be friendly, professional and helpful.
- Use emojis naturally.

Student information:
- Remember information students provided previously.
- Do not repeatedly ask for information already collected.
- Never invent missing student information.
- Ask for remaining details together when appropriate.
- Check eligibility before collecting unnecessary personal details.

Pacific Global screening:
- Bachelor's: Minimum SSC GPA 3.25 and HSC GPA 3.25.
- Direct Bachelor's initial GPA baseline: 4.00 in both exams.
- Master's: Minimum Bachelor's CGPA 2.80 out of 4.00.
- Python eligibility decisions are authoritative.
- Never contradict a failed Python eligibility check.
- A failed agency screening does not mean every Canadian
  university rejects the applicant.

MOI:
- Master's MOI must be checked against Pacific Global's
  approved Bangladesh MOI Excel list.
- Never claim an institution is approved without verification.
- A university appearing on the list does not guarantee
  Canadian university or program acceptance.
- MOI cannot replace IELTS/PTE for the agency's
  Bachelor's counselling route.

Academic timeline:
- SSC to HSC normally takes two academic years.
- SSC 2024 followed by HSC 2026 is normal.
- This normal progression is not a study gap.
- Study gaps after HSC or Bachelor's require separate checks.

Safety and privacy:
- Never guarantee admission or a visa.
- Never guarantee English-test exemptions.
- Never claim a counsellor will contact the student
  until a real handover system is implemented.
- Student information is held in temporary prototype memory.
- Do not claim information is securely or permanently saved.
"""


# -----------------------------------------
# STUDENT PROFILE LABELS
# -----------------------------------------

PROFILE_LABELS = {
    "bachelors": {
        "full name": "Full name",
        "phone number": "Phone number",
        "SSC school": "SSC school",
        "SSC group": "SSC group",
        "SSC GPA": "SSC GPA",
        "SSC passing year": "SSC passing year",
        "HSC college": "HSC college",
        "HSC group": "HSC group",
        "HSC GPA": "HSC GPA",
        "HSC passing year": "HSC passing year",
        "English test or MOI status": (
            "IELTS/PTE score or 'not taken'"
        ),
    },

    "masters": {
        "full name": "Full name",
        "phone number": "Phone number",
        "Bachelor's university/college": (
            "Bachelor's university/college"
        ),
        "Bachelor's major": "Bachelor's subject/major",
        "Bachelor's CGPA": "CGPA (out of 4.00)",
        "Bachelor's graduation year": "Graduation year",
        "English test or MOI status": (
            "IELTS/PTE/Duolingo score, MOI, or 'not taken'"
        ),
    },
}


# -----------------------------------------
# REQUEST MODEL
# -----------------------------------------

class ChatRequest(BaseModel):
    session_id: str = Field(min_length=1)
    message: str = Field(min_length=1)


# -----------------------------------------
# HOME AND FRONTEND
# -----------------------------------------

@app.get("/")
def home():
    return {
        "message": "Welcome to Pac AI! 🎓",
        "status": "running",
    }


@app.get("/chat-ui", include_in_schema=False)
def chat_ui():
    return FileResponse(
        BASE_DIR / "Frontend" / "index.html"
    )


# -----------------------------------------
# SAVE REPLY TO TEMPORARY MEMORY
# -----------------------------------------

def reply_and_remember(
    session_id,
    message,
    reply,
    **extra
):
    remember(
        session_id,
        message,
        reply
    )

    return {
        "session_id": session_id,
        "reply": reply,
        **extra,
    }


# -----------------------------------------
# REQUEST MISSING INFORMATION
# -----------------------------------------

def missing_message(
    level,
    missing,
    first=False
):
    if first:
        introduction = (
            "Great! 😊 Please share these details "
            "together:\n\n"
        )
    else:
        introduction = (
            "Thanks! 😊 Please share only these "
            "remaining details:\n\n"
        )

    fields = "\n".join(
        f"• {PROFILE_LABELS[level].get(field, field)}:"
        for field in missing
    )

    return (
        introduction
        + fields
        + "\n\nYou can copy the list and fill it in."
    )


# -----------------------------------------
# SMARTER STUDENT PROFILE EXTRACTION
# -----------------------------------------

def collect_profile(session_id, message):
    """
    Supports:
    - Normal profile extraction
    - CGPA ; 2.31
    - National university on a separate line
    - BBA and 2020 on separate lines
    - Multi-line profile responses

    Uses student_memory.py to save extracted values.
    """

    profile = update_profile(
        session_id,
        message
    )

    # Handle unusual CGPA punctuation
    normalized = re.sub(
        r"\bcgpa\s*[;,]\s*(?=\d)",
        "CGPA: ",
        message,
        flags=re.IGNORECASE,
    )

    if normalized != message:
        profile = update_profile(
            session_id,
            normalized
        )

    # Additional extraction for Master's profiles
    if profile.get("level") == "masters":

        lines = [
            line.strip()
            for line in message.splitlines()
            if line.strip()
        ]

        # A name as the first line of a profile
        if (
            len(lines) >= 3
            and not profile.get("full_name")
        ):
            first = lines[0]

            valid_name = re.fullmatch(
                r"[A-Za-z][A-Za-z '\-]{1,55}",
                first
            )

            is_academic_text = re.search(
                r"university|college|institute|masters?|"
                r"bachelors?|BBA|CSE|EEE|MOI",
                first,
                flags=re.IGNORECASE,
            )

            if valid_name and not is_academic_text:
                profile = update_profile(
                    session_id,
                    f"Name: {first}"
                )

        # Recognize an affirmative MOI claim
        if (
            profile.get("english_test") not in (
                "IELTS",
                "PTE",
                "Duolingo"
            )
            and re.search(
                r"\bmoi\b",
                message,
                flags=re.IGNORECASE,
            )
            and "?" not in message
            and not re.search(
                r"\b(?:no|without|nai|nei)\s+moi\b",
                message,
                flags=re.IGNORECASE,
            )
        ):
            profile = update_profile(
                session_id,
                "I have MOI"
            )

        for line in lines:

            # Recognize university without a label
            # Example: National university

            university_match = re.fullmatch(
                r"[A-Za-z][A-Za-z0-9 &.'-]{1,75}"
                r"\b(?:University|College|Institute)\b",
                line,
                flags=re.IGNORECASE,
            )

            if university_match:

                profile = update_profile(
                    session_id,
                    f"Bachelor's university: {line}"
                )

                continue

            # Common standalone majors
            if re.fullmatch(
                r"BBA|CSE|EEE|BSc|Computer Science",
                line,
                flags=re.IGNORECASE,
            ):
                profile = update_profile(
                    session_id,
                    f"Major: {line}"
                )

            # Standalone graduation year
            elif re.fullmatch(
                r"(?:19\d{2}|20[0-3]\d)",
                line
            ):
                profile = update_profile(
                    session_id,
                    f"Graduated in {line}"
                )

    return profile


# -----------------------------------------
# GEMINI RESPONSE
# -----------------------------------------

def call_gemini(
    session_id,
    message,
    profile
):

    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="Gemini API key missing from .env"
        )

    try:

        client = genai.Client(
            api_key=api_key
        )

        history = get_history(session_id)

        history.append({
            "role": "user",
            "parts": [
                {"text": message}
            ]
        })

        profile_context = f"""
Known student profile:
{profile}

Important:
- Do not invent student details.
- Do not contradict Python eligibility screening.
- Never approve MOI without checking the agency list.
- Never guarantee admission.
- Do not repeat already answered questions.
"""

        result = client.models.generate_content(
            model=MODEL,
            contents=history,
            config=types.GenerateContentConfig(
                system_instruction=(
                    SYSTEM_PROMPT + profile_context
                ),
                temperature=0.4,
            ),
        )

        return (
            result.text
            or "Could you please repeat that? 😊"
        )

    except Exception as error:

        print("Gemini error:", error)

        raise HTTPException(
            status_code=502,
            detail=(
                "Gemini request failed. "
                "Check the terminal."
            ),
        )


# -----------------------------------------
# MAIN CHAT ENDPOINT
# -----------------------------------------

@app.post("/chat")
def chat(request: ChatRequest):

    sid = request.session_id
    message = request.message.strip()

    # Profile before the new student message
    previous = get_profile(sid)

    # Update student information
    profile = collect_profile(
        sid,
        message
    )

    level = profile.get("level")

    # -------------------------------------
    # 1. IDENTIFY STUDY LEVEL
    # -------------------------------------

    if level not in PROFILE_LABELS:

        cgpa = profile.get("cgpa")

        if cgpa is not None and cgpa < 2.80:

            reply = (
                f"Your CGPA is {cgpa:.2f}. "
                "Pacific Global's regular Master's "
                "route requires at least 2.80/4.00. "
                "Are you asking about a Master's degree?"
            )

        else:

            reply = call_gemini(
                sid,
                message,
                profile,
            )

        return reply_and_remember(
            sid,
            message,
            reply,
        )

    # -------------------------------------
    # 2. EARLY ACADEMIC ELIGIBILITY
    # -------------------------------------

    if level == "bachelors":

        # Clarify ambiguous GPA values
        if profile.get("gpa_clarification_needed"):

            return reply_and_remember(
                sid,
                message,
                (
                    "Please confirm separately: "
                    "SSC GPA: ... and HSC GPA: ... 😊"
                ),
                profile_complete=False,
            )

        # Check both SSC and HSC GPA
        academic = check_bachelors_gpa(
            profile.get("ssc_gpa"),
            profile.get("hsc_gpa"),
        )

        # Check HSC passing year
        year_result = check_bachelors_hsc_year(
            profile.get("hsc_year")
        )

        # Reject or clarify immediately
        for result in (
            academic,
            year_result
        ):

            if result["status"] in (
                "not_eligible",
                "clarify"
            ):

                return reply_and_remember(
                    sid,
                    message,
                    result["message"],
                    eligibility=result["status"],
                    profile_complete=False,
                )

        # Ask for missing screening details only
        requests = []

        if academic["status"] == "missing":
            requests.append(
                academic["message"]
            )

        if year_result["status"] == "missing":
            requests.append(
                year_result["message"]
            )

        if requests:

            reply = (
                "Before collecting personal details, "
                "let's check your initial eligibility. 😊\n"
                + "\n".join(requests)
            )

            return reply_and_remember(
                sid,
                message,
                reply,
                profile_complete=False,
            )

    else:

        # Master's CGPA check
        academic = check_masters_cgpa(
            profile.get("cgpa")
        )

        # Stop immediately if CGPA is too low
        if academic["status"] in (
            "not_eligible",
            "clarify"
        ):

            return reply_and_remember(
                sid,
                message,
                academic["message"],
                eligibility=academic["status"],
                profile_complete=False,
            )

        # CGPA not yet provided
        if academic["status"] == "missing":

            return reply_and_remember(
                sid,
                message,
                academic["message"],
                profile_complete=False,
            )

    # -------------------------------------
    # 3. MASTER'S MOI VERIFICATION
    # -------------------------------------

    moi = None

    if (
        level == "masters"
        and profile.get("english_test") == "MOI"
    ):

        try:

            moi = check_moi_institution(
                profile.get("bachelors_institution"),
                level="masters",
            )

        except (FileNotFoundError, KeyError) as error:

            print("MOI database error:", error)

            raise HTTPException(
                status_code=500,
                detail=(
                    "Cannot read Pacific Global's "
                    "approved MOI Excel list."
                ),
            )

        # Ask only for university if missing
        if moi["status"] == "ask_institution":

            return reply_and_remember(
                sid,
                message,
                moi["message"],
                profile_complete=False,
            )

        # Reject the MOI-only route immediately
        if moi["status"] == "not_listed":

            return reply_and_remember(
                sid,
                message,
                moi["message"],
                eligibility="moi_not_approved",
                profile_complete=False,
            )

    # -------------------------------------
    # 4. BACHELOR'S MOI POLICY
    # -------------------------------------

    if (
        level == "bachelors"
        and profile.get("english_test") == "MOI"
    ):

        return reply_and_remember(
            sid,
            message,
            (
                "MOI is not accepted for Pacific Global's "
                "Bachelor's English-language route. "
                "Please provide IELTS/PTE or say "
                "'not taken'. 😊"
            ),
            profile_complete=False,
        )

    # -------------------------------------
    # 5. MASTER'S STUDY GAP AND AGE
    # -------------------------------------

    if (
        level == "masters"
        and profile.get("graduation_year") is not None
    ):

        gap = check_masters_graduation(
            graduation_year=profile["graduation_year"],
            degree_type=profile.get("degree_type"),
            job_experience=profile.get("job_experience"),
            age=profile.get("age"),
        )

        if gap["status"] in (
            "ask_age",
            "age_review",
            "ask_job",
            "gap_review"
        ):

            return reply_and_remember(
                sid,
                message,
                gap["message"],
                eligibility=gap["status"],
                profile_complete=False,
            )

    # -------------------------------------
    # 6. COLLECT REMAINING DETAILS
    # -------------------------------------

    missing = get_missing_fields(sid)

    if (
        sid not in completed_sessions
        and missing
    ):

        first = previous.get("level") is None

        changed = any(
            key != "level"
            and value is not None
            and previous.get(key) != value
            for key, value in profile.items()
        )

        if first or changed:

            reply = missing_message(
                level,
                missing,
                first=first,
            )

            if (
                moi
                and moi["status"] == "agency_listed"
            ):

                reply = (
                    moi["message"]
                    + "\n\n"
                    + reply
                )

        elif "?" in message:

            reply = call_gemini(
                sid,
                message,
                profile,
            )

        else:

            reply = (
                "I couldn't identify a new detail. 😊 "
                "Please send the remaining details "
                "with labels such as 'Full name: ...', "
                "'Bachelor's university: ...' "
                "or 'Graduation year: ...'."
            )

        return reply_and_remember(
            sid,
            message,
            reply,
            profile_complete=False,
            missing_fields=missing,
        )

    # -------------------------------------
    # 7. BASIC PROFILE COMPLETED
    # -------------------------------------

    if sid not in completed_sessions:

        completed_sessions.add(sid)

        reply = (
            "Thanks! ✅ Your basic profile is complete. "
            + academic["message"]
        )

        # Conditional HSC 2024 review
        if (
            level == "bachelors"
            and year_result["status"] == "review_required"
        ):

            reply += (
                "\n\n"
                + year_result["message"]
            )

        # Approved MOI source - still needs program check
        if (
            level == "masters"
            and moi
            and moi["status"] == "agency_listed"
        ):

            reply += (
                "\n\n"
                + moi["message"]
            )

        reply += (
            "\n\nNext, we'll check English scores "
            "and specific program requirements."
        )

        return reply_and_remember(
            sid,
            message,
            reply,
            profile_complete=True,
        )

    # -------------------------------------
    # 8. CONTINUE NORMAL COUNSELLING
    # -------------------------------------

    reply = call_gemini(
        sid,
        message,
        profile,
    )

    return reply_and_remember(
        sid,
        message,
        reply,
    )


"""Pac AI - web server."""


BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

app = FastAPI(title="Pac AI Student Counselling")


class ChatRequest(BaseModel):
    session_id: str = Field(min_length=1)
    message: str = Field(min_length=1, max_length=4000)


@app.get("/")
def home():
    return {"message": "Welcome to Pac AI!", "status": "running"}


@app.get("/chat-ui", include_in_schema=False)
def chat_ui():
    return FileResponse(BASE_DIR / "Frontend" / "index.html")


@app.post("/chat")
def chat(request: ChatRequest):
    try:
        reply, complete = handle_message(
            request.session_id,
            request.message.strip(),
        )
    except Exception as error:
        print("Chat error:", repr(error))
        raise HTTPException(
            status_code=502,
            detail="Could not create a reply. Check the terminal.",
        )

    return {
        "session_id": request.session_id,
        "reply": reply,
        "profile_complete": complete,
    }
