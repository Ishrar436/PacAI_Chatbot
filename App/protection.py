"""
Pac AI - protection for the public website

Limits how many messages can be sent, so nobody can flood the chat or run up
the Gemini bill, and how many wrong passwords can be tried.
"""

import os
import re
import time
from collections import deque
from threading import Lock


MINUTE = 60
DAY = 24 * 60 * MINUTE


class Limiter:
    """Allow a number of events for each key (a chat, an IP...) in a time."""

    def __init__(self, limit, seconds):
        self.limit = limit
        self.seconds = seconds
        self._events = {}
        self._lock = Lock()
        self._next_tidy = 0

    def _recent(self, key, now):
        events = self._events.get(key)

        while events and events[0] <= now - self.seconds:
            events.popleft()

        return events or ()

    def is_full(self, key):
        with self._lock:
            return len(self._recent(key, time.monotonic())) >= self.limit

    def add(self, key):
        """Count one event. Return False if the limit was already reached."""

        now = time.monotonic()

        with self._lock:
            if now >= self._next_tidy:
                self._next_tidy = now + self.seconds
                for old in list(self._events):
                    if not self._recent(old, now):
                        del self._events[old]

            if len(self._recent(key, now)) >= self.limit:
                return False

            self._events.setdefault(key, deque()).append(now)
            return True

    def clear(self):
        with self._lock:
            self._events.clear()


# -----------------------------------------
# LIMITS YOU MAY WANT TO CHANGE
# -----------------------------------------

# Many students can share one IP address (mobile data, office or campus
# Wi-Fi), so the IP limits are higher than one student needs.
per_chat = Limiter(10, MINUTE)
per_ip = Limiter(100, 10 * MINUTE)
per_ip_day = Limiter(500, DAY)
open_chat = Limiter(100, 10 * MINUTE)  # continuing an earlier chat
wrong_passwords = Limiter(10, 15 * MINUTE)
drafts = Limiter(40, 10 * MINUTE)  # AI messages for counsellors

# For the whole website. Set MAX_MESSAGES_PER_DAY in .env to change it.
everyone = Limiter(2000, DAY)


def read_daily_limit():
    value = os.getenv("MAX_MESSAGES_PER_DAY", "").strip()

    if value.isdigit():
        everyone.limit = int(value)


def client_ip(request):
    """
    The visitor's IP address.

    Online, every visitor reaches us through the hosting company's proxy.
    CLIENT_IP_HEADER names the header where that proxy puts the real address.
    Only set it to a header that visitors cannot fake.
    """

    header = os.getenv("CLIENT_IP_HEADER", "").strip()
    found = request.headers.get(header, "").strip() if header else ""
    return found or (request.client.host if request.client else "unknown")


def check_message(session_id, ip):
    """Return None if the message is allowed, or "slow" or "day"."""

    if not per_chat.add(session_id) or not per_ip.add(ip):
        return "slow"

    if not per_ip_day.add(ip) or not everyone.add("all"):
        return "day"

    return None


def allowed_sites():
    """Websites that may show the chat, from ALLOWED_SITES in .env."""

    sites = re.split(r"[\s,]+", os.getenv("ALLOWED_SITES", ""))
    return [
        site.rstrip("/") for site in sites
        if re.fullmatch(
            r"(https://[A-Za-z0-9.-]+|http://localhost)(:\d+)?/?", site
        )
    ]


def is_live():
    """PAC_AI_LIVE=yes means real students are using the chat."""

    return os.getenv("PAC_AI_LIVE", "").strip().lower() in (
        "1", "yes", "true",
    )
