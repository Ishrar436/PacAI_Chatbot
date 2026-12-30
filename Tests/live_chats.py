"""
Sample chats with the real Gemini. All students are made up.

Run this after changing a prompt or the Gemini model:
    python -m Tests live

Each chat checks what was understood and decided, not the exact words,
because Gemini writes a little differently every time.
"""

import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from uuid import uuid4

from dotenv import dotenv_values


# The free Gemini plan allows 15 requests in a minute
SECONDS_BETWEEN_REQUESTS = 4.2

# (name, messages, check). check gets the saved details, the state and the
# replies, and returns True if they are right.
CHATS = [
    (
        "Master's, eligible",
        ["I want to do a Master's in Canada. Name Rafi Test, phone "
         "01712345678, BSc in CSE from North South University, passed 2025, "
         "CGPA 3.4, working since then. IELTS 7, lowest band 6.5"],
        lambda p, s, r: s["status"] == "Eligible" and p["cgpa"] == 3.4
        and p["graduation_year"] == 2025,
    ),
    (
        "Master's in Banglish, IELTS too low, then what if",
        ["ami canada te masters korte chai. nam Mitu Test, 01812345678, "
         "BRAC University theke BBA, 2025 e pass, cgpa 3.3, job kortesi. "
         "ielts 5.5, lowest 5",
         "What if I get IELTS 7?"],
        lambda p, s, r: s["status"] == "Needs English score"
        and p["english_score"] == 5.5 and "eligible" in r[-1].lower(),
    ),
    (
        "Master's in Bangla, CGPA too low",
        ["আমি কানাডায় মাস্টার্স করতে চাই। নাম সুমি টেস্ট, ফোন 01912345678, ঢাকা "
         "বিশ্ববিদ্যালয় থেকে বিবিএ, পাস ২০২৫, সিজিপিএ ২.১, চাকরি করছি। "
         "আইইএলটিএস ৭, সর্বনিম্ন ৬.৫"],
        lambda p, s, r: s["status"] == "Not eligible" and p["cgpa"] == 2.1,
    ),
    (
        "Bachelor's, HSC 2024, not at a university",
        ["Bachelor's in Canada, Computer Science. Name Tanvir Test, phone "
         "01612345678. SSC 2022 GPA 5 from Test School, HSC 2024 GPA 5 "
         "science from Test College. I am not studying at any university "
         "now. IELTS 7, lowest 6.5"],
        lambda p, s, r: s["status"] == "Eligible" and p["hsc_year"] == 2024
        and p["currently_enrolled"] is False,
    ),
    (
        "Asks only for what is missing",
        ["Masters in Canada. Name Nila Test, BSc CSE from AIUB, passed 2025, "
         "CGPA 3.5, working now, IELTS 7 lowest 6.5"],
        lambda p, s, r: "phone" not in p and "phone" in r[0].lower()
        and "cgpa" not in r[0].lower(),
    ),
    (
        "Wants a counsellor",
        ["can i talk to a real person please"],
        lambda p, s, r: s.get("wants_counsellor") is True,
    ),
    (
        "Does not want to be saved",
        ["my name is Rana Test. please don't save my information"],
        lambda p, s, r: s.get("do_not_save") is True,
    ),
    (
        "Remembers the month of a planned test",
        ["Masters in Canada. Name Sadia Test, 01512345678, BBA from NSU, "
         "passed 2025, CGPA 3.4, doing a job. No IELTS yet, next March e "
         "dibo"],
        lambda p, s, r: s["status"] == "Needs English score"
        and str(p.get("test_month")).endswith("-03"),
    ),
    (
        "Fees come from the Excel data",
        ["Show me the cheapest CSE master's courses in Canada"],
        lambda p, s, r: "14,970" in r[0],
    ),
]


def run():
    env_file = Path(__file__).resolve().parent.parent / ".env"
    os.environ["GEMINI_API_KEY"] = (
        dotenv_values(env_file).get("GEMINI_API_KEY") or ""
    )

    from App import chatbot, leads, main  # noqa: F401  (main reads .env)

    real_gemini, guard, next_start = chatbot._gemini, Lock(), [0.0]
    without_gemini = []
    simple_reading = chatbot._read_without_gemini

    def paced(*args, **config):
        with guard:
            wait = next_start[0] - time.monotonic()
            next_start[0] = max(next_start[0], time.monotonic())
            next_start[0] += SECONDS_BETWEEN_REQUESTS

        time.sleep(max(0, wait))
        return real_gemini(*args, **config)

    def counted(session_id, message):
        without_gemini.append(session_id)
        return simple_reading(session_id, message)

    chatbot._gemini = paced
    chatbot._read_without_gemini = counted

    def chat(sample):
        name, messages, check = sample
        session_id, replies, problem = str(uuid4()), [], ""

        try:
            for message in messages:
                replies.append(chatbot.handle_message(session_id, message)[0])

            passed = check(
                chatbot.student_profiles[session_id],
                chatbot.session_state[session_id], replies,
            )
        except Exception as error:
            passed, problem = False, repr(error)[:200]

        if session_id in without_gemini:
            problem += " (Gemini was not available, so run this again)"

        return name, messages, replies, passed, problem

    leads.list_students()  # creates the temporary database

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(chat, CHATS))

    for name, messages, replies, passed, problem in results:
        print("PASS" if passed else "FAIL", name + problem)

        if not passed:
            for number, message in enumerate(messages):
                print("  Student:", message)
                if number < len(replies):
                    print("  Pac AI: ", replies[number].replace("\n", " "))

    failed = sum(not result[3] for result in results)
    print(f"\n{len(results) - failed} of {len(results)} chats passed")
    return failed > 0
