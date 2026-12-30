"""
Pac AI - student storage

Saves each student, their eligibility result and their chat in one SQLite
file. The file is kept outside OneDrive on purpose: it holds private student
details, and cloud syncing can damage a database that is in use.

Default place: C:\\Users\\<you>\\PacAI\\students.db
To change it, set PAC_AI_DB in the .env file.

A copy is made every day in the "backups" folder next to it.
"""

import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font


FOLLOW_UP_STATUSES = ("New", "Contacted", "Closed")

BACKUPS_TO_KEEP = 7  # one for each day

# The online server is not in Bangladesh, so "today" needs this
DHAKA = timezone(timedelta(hours=6))

TABLES = """
CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    name TEXT,
    phone TEXT,
    level TEXT,
    country TEXT,
    result TEXT NOT NULL,
    wants_counsellor INTEGER NOT NULL DEFAULT 0,
    follow_up TEXT NOT NULL DEFAULT 'New',
    notes TEXT NOT NULL DEFAULT '',
    profile TEXT NOT NULL,
    state TEXT NOT NULL,
    next_call TEXT,
    asked_at TEXT,
    handled_at TEXT
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_student ON messages(student_id);
CREATE TABLE IF NOT EXISTS do_not_save (chat TEXT PRIMARY KEY);
"""

# Added later, so an older database gets them when the server starts.
#   next_call   date the counsellor wants to call again
#   asked_at    last time the student asked for a counsellor
#   handled_at  last time a counsellor saved this student
NEW_COLUMNS = ("next_call", "asked_at", "handled_at")


def database_path():
    return Path(
        os.getenv("PAC_AI_DB") or Path.home() / "PacAI" / "students.db"
    )


@contextmanager
def _connect():
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)

    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA secure_delete = ON")
        connection.executescript(TABLES)
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(students)")
        }

        for name in NEW_COLUMNS:
            if name not in columns:
                connection.execute(
                    f"ALTER TABLE students ADD COLUMN {name} TEXT"
                )

        with connection:  # saves everything, or nothing if there is an error
            yield connection
    finally:
        connection.close()


def prepare():
    """Create or update the database before the first student writes."""

    with _connect():
        pass


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def today():
    return datetime.now(DHAKA).date()


# -----------------------------------------
# USED BY THE CHAT
# -----------------------------------------

def save_student(session_id, profile, state, history):
    """
    Add or update a student.

    history is the recent chat. The first save stores all of it, and later
    saves add only the newest question and reply.
    """

    now = utc_now()
    values = {
        "session_id": session_id,
        "now": now,
        "name": profile.get("full_name"),
        "phone": profile.get("phone"),
        "level": profile.get("level"),
        "country": profile.get("target_country"),
        "result": state.get("status") or "Collecting details",
        "wants": int(bool(state.get("wants_counsellor"))),
        "asked_at": state.get("asked_at"),
        "profile": json.dumps(profile, ensure_ascii=False),
        "state": json.dumps(state, ensure_ascii=False),
    }

    with _connect() as db:
        known = db.execute(
            "SELECT id FROM students WHERE session_id = ?", (session_id,)
        ).fetchone()

        db.execute(
            """
            INSERT INTO students (
                session_id, created_at, updated_at, name, phone, level,
                country, result, wants_counsellor, asked_at, profile, state
            ) VALUES (
                :session_id, :now, :now, :name, :phone, :level,
                :country, :result, :wants, :asked_at, :profile, :state
            )
            ON CONFLICT(session_id) DO UPDATE SET
                updated_at = :now, name = :name, phone = :phone,
                level = :level, country = :country, result = :result,
                wants_counsellor = :wants, asked_at = :asked_at,
                profile = :profile, state = :state
            """,
            values,
        )

        student_id = db.execute(
            "SELECT id FROM students WHERE session_id = ?", (session_id,)
        ).fetchone()["id"]

        db.executemany(
            "INSERT INTO messages (student_id, role, text, created_at) "
            "VALUES (?, ?, ?, ?)",
            [
                (student_id, m["role"], m["parts"][0]["text"], now)
                for m in (history[-2:] if known else history)
            ],
        )


def load_student(session_id, messages=None):
    """
    Return (profile, state, recent chat), or None if not saved.

    Give the number of messages to also get the time of each one.
    """

    with _connect() as db:
        row = db.execute(
            "SELECT id, profile, state FROM students WHERE session_id = ?",
            (session_id,),
        ).fetchone()

        if row is None:
            return None

        recent = db.execute(
            "SELECT role, text, created_at FROM messages "
            "WHERE student_id = ? ORDER BY id DESC LIMIT ?",
            (row["id"], messages or 20),
        ).fetchall()

    history = [
        {"role": m["role"], "parts": [{"text": m["text"]}]}
        | ({"time": m["created_at"]} if messages else {})
        for m in reversed(recent)
    ]
    return json.loads(row["profile"]), json.loads(row["state"]), history


def _chat_code(session_id):
    """A code that shows we know a chat, without storing its id."""

    return hashlib.sha256(session_id.encode()).hexdigest()


def stop_saving(session_id):
    """Delete a chat, also from the backups, and never save it again."""

    with _connect() as db:
        db.execute(
            "DELETE FROM students WHERE session_id = ?", (session_id,)
        )
        db.execute(
            "INSERT OR IGNORE INTO do_not_save VALUES (?)",
            (_chat_code(session_id),),
        )

    _delete_from_backups(session_id)


def _delete_from_backups(session_id):
    for file in _backups():
        copy = sqlite3.connect(file, timeout=10)

        try:
            copy.execute("PRAGMA foreign_keys = ON")
            copy.execute("PRAGMA secure_delete = ON")

            with copy:
                copy.execute(
                    "DELETE FROM students WHERE session_id = ?",
                    (session_id,),
                )
        finally:
            copy.close()


def must_not_save(session_id):
    with _connect() as db:
        return db.execute(
            "SELECT 1 FROM do_not_save WHERE chat = ?",
            (_chat_code(session_id),),
        ).fetchone() is not None


# -----------------------------------------
# DAILY BACKUP
# -----------------------------------------

def _backups():
    """Backup files, oldest first."""

    folder = database_path().parent / "backups"
    return sorted(folder.glob("students-????-??-??.db"))


def back_up():
    """Make today's copy if there is none yet. Return True if one was made."""

    folder = database_path().parent / "backups"
    file = folder / f"students-{today()}.db"

    if file.exists() or not database_path().exists():
        return False

    folder.mkdir(exist_ok=True)
    unfinished = file.with_suffix(".tmp")
    unfinished.unlink(missing_ok=True)

    with _connect() as db:
        copy = sqlite3.connect(unfinished)

        try:
            db.backup(copy)
        finally:
            copy.close()

    unfinished.replace(file)

    for old in _backups()[:-BACKUPS_TO_KEEP]:
        old.unlink()

    return True


# -----------------------------------------
# USED BY THE COUNSELLOR PAGE
# -----------------------------------------

def list_students():
    """Newest first. Students asking for a counsellor come on top."""

    with _connect() as db:
        rows = db.execute(
            """
            SELECT s.id, s.created_at, s.updated_at, s.name, s.phone,
                   s.level, s.country, s.result, s.wants_counsellor,
                   s.follow_up, s.notes, s.next_call, s.asked_at,
                   s.handled_at, s.profile,
                   EXISTS (
                       SELECT 1 FROM students o
                       WHERE o.id != s.id
                       AND substr(o.phone, -10) = substr(s.phone, -10)
                   ) AS same_phone
            FROM students s
            ORDER BY (s.wants_counsellor AND s.follow_up = 'New') DESC,
                     s.updated_at DESC, s.id DESC
            """
        ).fetchall()

    return [
        {**dict(row), "profile": json.loads(row["profile"])} for row in rows
    ]


def get_student(student_id):
    with _connect() as db:
        row = db.execute(
            "SELECT * FROM students WHERE id = ?", (student_id,)
        ).fetchone()

        if row is None:
            return None

        messages = db.execute(
            "SELECT role, text, created_at FROM messages "
            "WHERE student_id = ? ORDER BY id",
            (student_id,),
        ).fetchall()

    student = dict(row)
    student["profile"] = json.loads(student["profile"])
    student.pop("state")
    student["messages"] = [dict(m) for m in messages]
    return student


def update_student(student_id, follow_up, notes, next_call=None):
    """Save the counsellor's changes. next_call is a date or None."""

    with _connect() as db:
        return db.execute(
            "UPDATE students SET follow_up = ?, notes = ?, next_call = ?, "
            "handled_at = ? WHERE id = ?",
            (
                follow_up, notes, next_call and next_call.isoformat(),
                utc_now(), student_id,
            ),
        ).rowcount > 0


def delete_student(student_id):
    """
    Delete a student and their chat, also from the backups.

    Return the chat's session id.
    """

    with _connect() as db:
        row = db.execute(
            "SELECT session_id FROM students WHERE id = ?", (student_id,)
        ).fetchone()

        if row is None:
            return None

        db.execute("DELETE FROM students WHERE id = ?", (student_id,))

    _delete_from_backups(row["session_id"])
    return row["session_id"]


# Profile details in the order counsellors read them
DETAIL_LABELS = {
    "bachelors_institution": "Bachelor's university",
    "bachelors_major": "Bachelor's subject",
    "graduation_year": "Bachelor's passing year",
    "cgpa": "CGPA",
    "degree_years": "Degree length (years)",
    "has_worked_or_studied": "Worked or studied since",
    "ssc_institution": "SSC school",
    "ssc_gpa": "SSC GPA",
    "ssc_year": "SSC year",
    "hsc_institution": "HSC college",
    "hsc_group": "HSC group",
    "hsc_gpa": "HSC GPA",
    "hsc_year": "HSC year",
    "currently_enrolled": "At a university now",
    "a_level_results": "O/A-Level results",
    "preferred_subject": "Wants to study",
    "english_test": "English test",
    "english_score": "Score",
    "english_lowest": "Lowest band",
    "english_plan": "Planning a test",
    "test_month": "Test planned for",
    "age": "Age",
}


def readable(value):
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return "" if value is None else value


def student_details(profile):
    """[label, value] pairs for the details the student gave."""

    return [
        [label, readable(profile[field])]
        for field, label in DETAIL_LABELS.items()
        if profile.get(field) is not None
    ]


def export_excel():
    with _connect() as db:
        rows = db.execute(
            "SELECT * FROM students ORDER BY updated_at DESC, id DESC"
        ).fetchall()

    book = Workbook()
    sheet = book.active
    sheet.title = "Students"
    sheet.append(
        ["ID", "Name", "Phone", "Level", "Country", "Result",
         "Asked for counsellor", "Follow-up", "Call again on", "Notes"]
        + list(DETAIL_LABELS.values())
        + ["First chat (UTC)", "Last chat (UTC)"]
    )

    for row in rows:
        profile = json.loads(row["profile"])
        sheet.append(
            [row["id"], row["name"], row["phone"],
             (row["level"] or "").capitalize(), row["country"],
             row["result"], readable(bool(row["wants_counsellor"])),
             row["follow_up"], row["next_call"], row["notes"]]
            + [readable(profile.get(field)) for field in DETAIL_LABELS]
            + [row["created_at"][:16].replace("T", " "),
               row["updated_at"][:16].replace("T", " ")]
        )

        # Student text must never run as an Excel formula
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"

    for cell in sheet[1]:
        cell.font = Font(bold=True)

    for column in sheet.columns:
        longest = max(len(str(cell.value or "")) for cell in column)
        sheet.column_dimensions[column[0].column_letter].width = min(
            longest + 2, 40
        )

    sheet.freeze_panes = "C2"
    sheet.auto_filter.ref = sheet.dimensions

    file = BytesIO()
    book.save(file)
    return file.getvalue()
