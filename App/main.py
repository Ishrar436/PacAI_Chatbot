"""Pac AI - web server."""

import os
import secrets
import time
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from threading import Thread
from typing import Literal
from uuid import UUID

from dotenv import load_dotenv
from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Request,
    Response,
)
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from App import leads
from App.chatbot import CONTACT, forget_session, handle_message, saved_chat
from App.database import load_master_courses
from App.followups import add_reasons, reasons_to_call, write_draft
from App.protection import (
    allowed_sites,
    check_message,
    client_ip,
    drafts,
    is_live,
    open_chat,
    read_daily_limit,
    wrong_passwords,
)


BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")


# -----------------------------------------
# STARTING THE SERVER
# -----------------------------------------

def password_length():
    return 12 if is_live() else 8


def check_settings():
    """Do not go live with something missing."""

    problems = []

    if not os.getenv("GEMINI_API_KEY"):
        problems.append("GEMINI_API_KEY is missing.")

    if len(os.getenv("COUNSELLOR_PASSWORD", "")) < password_length():
        problems.append(
            f"COUNSELLOR_PASSWORD needs {password_length()} or more "
            "characters."
        )

    if not os.getenv("PAC_AI_DB"):
        problems.append(
            "PAC_AI_DB is missing. It must be on a disk that is kept when "
            "the server restarts."
        )
    elif not leads.database_path().parent.is_dir():
        problems.append(
            f"The folder {leads.database_path().parent} does not exist. "
            "Check that the disk is connected."
        )

    if problems and is_live():
        raise RuntimeError("Pac AI cannot go live:\n" + "\n".join(problems))


def keep_backups():
    while True:
        try:
            if leads.back_up():
                print("Daily backup made.")
        except Exception as error:
            print("BACKUP FAILED:", repr(error))

        time.sleep(60 * 60)


@asynccontextmanager
async def start(_):
    check_settings()
    read_daily_limit()
    leads.prepare()
    load_master_courses()  # so the first student does not have to wait
    Thread(target=keep_backups, daemon=True).start()
    yield


app = FastAPI(
    title="Pac AI Student Counselling",
    lifespan=start,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

MAX_REQUEST_SIZE = 100_000


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.method in ("POST", "PUT", "PATCH"):
        size = request.headers.get("content-length", "")

        if not size.isdigit():
            return JSONResponse({"detail": "Size is missing."}, 411)
        if int(size) > MAX_REQUEST_SIZE:
            return JSONResponse({"detail": "Too large."}, 413)

    response = await call_next(request)

    # Only our own page and the websites in ALLOWED_SITES can show the chat
    if request.url.path in ("/", "/chat-ui"):
        frames = " ".join(["'self'", *allowed_sites()])
    else:
        frames = "'none'"

    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; "
        f"frame-ancestors {frames}"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"

    if is_live():
        response.headers["Strict-Transport-Security"] = "max-age=31536000"

    return response


# -----------------------------------------
# STUDENT CHAT
# -----------------------------------------

class ChatRequest(BaseModel):
    session_id: UUID  # random, so nobody can guess another student's chat
    message: str = Field(min_length=1, max_length=4000)


@app.get("/health")
async def health():
    return {"status": "running", "live": is_live()}


@app.get("/")
@app.get("/chat-ui")
def chat_ui():
    return FileResponse(
        BASE_DIR / "Frontend" / "index.html",
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/widget.js")
def widget():
    """The chat button for the Pacific Global website."""

    return FileResponse(
        BASE_DIR / "Frontend" / "widget.js",
        media_type="text/javascript",
        headers={"Cache-Control": "max-age=3600"},
    )


TOO_MANY = {
    "slow": "You are sending messages quickly. Please wait a minute and try "
            "again.",
    "day": "I cannot answer more messages today. Please call our "
           f"counsellors on {CONTACT}.",
}


@app.post("/chat")
def chat(request: ChatRequest, http: Request):
    session_id = str(request.session_id)
    blocked = check_message(session_id, client_ip(http))

    if blocked:
        raise HTTPException(status_code=429, detail=TOO_MANY[blocked])

    try:
        reply, complete = handle_message(
            session_id,
            request.message.strip(),
        )
    except Exception as error:
        # Only the error type, because the text can hold student details
        print(
            "Chat error:", type(error).__name__, getattr(error, "code", "")
        )
        raise HTTPException(
            status_code=502, detail="Could not create a reply."
        )

    return {
        "session_id": session_id,
        "reply": reply,
        "profile_complete": complete,
    }


class SavedChatRequest(BaseModel):
    session_id: UUID


@app.post("/chat/saved")
def earlier_chat(request: SavedChatRequest, http: Request):
    """
    An earlier chat, for the browser that started it.

    The id is sent in the body because web addresses are written to logs.
    """

    if not open_chat.add(client_ip(http)):
        raise HTTPException(status_code=429, detail=TOO_MANY["slow"])

    return JSONResponse(
        saved_chat(str(request.session_id)),
        headers={"Cache-Control": "no-store"},
    )


# -----------------------------------------
# COUNSELLOR PAGE (password needed)
# -----------------------------------------

login = HTTPBasic(realm="Pac AI counsellors")


def check_login(
    request: Request,
    response: Response,
    given: HTTPBasicCredentials = Depends(login),
):
    password = os.getenv("COUNSELLOR_PASSWORD", "")

    if len(password) < password_length():
        raise HTTPException(
            status_code=503,
            detail=(
                "Set COUNSELLOR_PASSWORD in the .env file "
                f"({password_length()} or more characters), then restart "
                "the server."
            ),
        )

    ip = client_ip(request)

    if wrong_passwords.is_full(ip):
        raise HTTPException(
            status_code=429,
            detail="Too many wrong passwords. Try again in 15 minutes.",
        )

    name_ok = secrets.compare_digest(
        given.username.strip().lower().encode(), b"counsellor"
    )
    password_ok = secrets.compare_digest(
        given.password.encode(), password.encode()
    )

    if not (name_ok and password_ok):
        wrong_passwords.add(ip)
        raise HTTPException(
            status_code=401,
            detail="Wrong name or password.",
            headers={"WWW-Authenticate": 'Basic realm="Pac AI counsellors"'},
        )

    response.headers["Cache-Control"] = "no-store"


def from_our_page(x_pac_ai: str = Header(default="")):
    """Other websites cannot send this header, so they cannot make changes."""

    if x_pac_ai != "1":
        raise HTTPException(status_code=403, detail="Not allowed.")


counsellor = APIRouter(
    prefix="/counsellor",
    dependencies=[Depends(check_login)],
    include_in_schema=False,
)


class FollowUp(BaseModel):
    follow_up: Literal[leads.FOLLOW_UP_STATUSES]
    notes: str = Field(default="", max_length=5000)
    next_call: date | None = None


class DraftRequest(BaseModel):
    language: Literal["English", "Bangla"] = "English"


@counsellor.get("")
def counsellor_page():
    return FileResponse(
        BASE_DIR / "Frontend" / "counsellor.html",
        headers={"Cache-Control": "no-store"},
    )


@counsellor.get("/my-ip")
def my_ip(request: Request):
    """Use this once after going live. See GO_LIVE.md."""

    return {"your_ip": client_ip(request)}


@counsellor.get("/students")
def students():
    today = leads.today()
    return {
        "today": today,
        "students": [add_reasons(s, today) for s in leads.list_students()],
    }


@counsellor.get("/students/{student_id}")
def student(student_id: int):
    found = leads.get_student(student_id)

    if found is None:
        raise HTTPException(status_code=404, detail="Student not found.")

    found.pop("session_id")
    found["reasons"] = [
        reason for _, reason in reasons_to_call(found, leads.today())
    ]
    found["details"] = leads.student_details(found.pop("profile"))
    return found


@counsellor.post(
    "/students/{student_id}/draft", dependencies=[Depends(from_our_page)]
)
def draft(student_id: int, request: DraftRequest):
    found = leads.get_student(student_id)

    if found is None:
        raise HTTPException(status_code=404, detail="Student not found.")

    if not drafts.add("all"):
        raise HTTPException(status_code=429, detail="Please wait a minute.")

    reasons = [r for _, r in reasons_to_call(found, leads.today())]

    try:
        return write_draft(found, reasons, request.language)
    except Exception as error:
        print("Draft error:", type(error).__name__, getattr(error, "code", ""))
        raise HTTPException(status_code=502, detail="Could not write it.")


@counsellor.put(
    "/students/{student_id}", dependencies=[Depends(from_our_page)]
)
def save_follow_up(student_id: int, change: FollowUp):
    if not leads.update_student(
        student_id, change.follow_up, change.notes, change.next_call
    ):
        raise HTTPException(status_code=404, detail="Student not found.")

    return {"saved": True}


@counsellor.delete(
    "/students/{student_id}", dependencies=[Depends(from_our_page)]
)
def delete_student(student_id: int):
    session_id = leads.delete_student(student_id)

    if session_id is None:
        raise HTTPException(status_code=404, detail="Student not found.")

    forget_session(session_id)
    return {"deleted": True}


@counsellor.get("/export")
def export():
    return Response(
        leads.export_excel(),
        media_type=(
            "application/vnd.openxmlformats-officedocument"
            ".spreadsheetml.sheet"
        ),
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": (
                f'attachment; filename="Pac_AI_Students_{leads.today()}.xlsx"'
            ),
        },
    )


app.include_router(counsellor)
