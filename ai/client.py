"""One place for talking to Claude: the key, the model, spending limits, saved answers and errors.

Spending is capped three ways. A daily limit per kind of request, shared by every visitor to this
server and reset at 00:00 UTC. A per-visit limit, kept in the app. And saved answers, so the same
request on the same day costs nothing.
"""
import hashlib
import json
import logging
import os
import threading
from collections import OrderedDict
from datetime import datetime, timezone

import anthropic

log = logging.getLogger("ai")

# Set AI_MODEL to try another model. The default needs the standard 30-day data retention on the account.
MODEL = os.environ.get("AI_MODEL", "claude-opus-5-6")
FALLBACK_BETA = "server-side-fallback-2026-07-01"

# questions a visitor types (Ask, hype check) and text the app writes on its own (daily summary,
# reading levels, chart descriptions) have separate limits, so one can't use up the other
DAILY_LIMITS = {"visitor": int(os.environ.get("AI_DAILY_VISITOR_LIMIT", "150")),
                "writer": int(os.environ.get("AI_DAILY_WRITER_LIMIT", "300"))}
PER_VISIT_LIMIT = 8


def _secret(name):
    """A key from the environment, or from Streamlit's secrets, top level or in a [section]."""
    v = (os.environ.get(name) or "").strip()
    if v:
        return v
    try:
        import streamlit as st
        secrets = st.secrets.to_dict()
    except Exception:
        return None
    if secrets.get(name):
        return str(secrets[name])
    for section in secrets.values():
        if isinstance(section, dict) and section.get(name):
            return str(section[name])
    return None


def available():
    return bool(_secret("ANTHROPIC_API_KEY"))


def client():
    return anthropic.Anthropic(api_key=_secret("ANTHROPIC_API_KEY"), max_retries=2, timeout=90.0)


class AIError(Exception):
    """A message safe to show a visitor. billed: the request reached the model and was charged."""

    def __init__(self, message, billed=False):
        super().__init__(message)
        self.billed = billed


class Budget:
    """A daily request limit per kind, shared by every visitor to this server."""

    def __init__(self, limits):
        self.limits, self._day, self._used, self._lock = dict(limits), None, {}, threading.Lock()

    def _roll(self, today):
        if today != self._day:
            self._day, self._used = today, {}

    def take(self, kind, today=None):
        with self._lock:
            self._roll(today or datetime.now(timezone.utc).date())
            if self._used.get(kind, 0) >= self.limits[kind]:
                return False
            self._used[kind] = self._used.get(kind, 0) + 1
            return True

    def give_back(self, kind):
        with self._lock:
            self._used[kind] = max(self._used.get(kind, 0) - 1, 0)

    def left(self, kind, today=None):
        with self._lock:
            self._roll(today or datetime.now(timezone.utc).date())
            return max(self.limits[kind] - self._used.get(kind, 0), 0)


BUDGET = Budget(DAILY_LIMITS)


class Saved:
    """Answers saved for the rest of the UTC day, keyed on the request."""

    def __init__(self, size=2000):
        self._d, self._lock, self.size = OrderedDict(), threading.Lock(), size

    @staticmethod
    def key(*parts):
        day = datetime.now(timezone.utc).date().isoformat()
        raw = json.dumps(parts, sort_keys=True, default=str, ensure_ascii=False)
        return day + ":" + hashlib.sha256(raw.encode()).hexdigest()[:24]

    def get(self, key):
        with self._lock:
            if key in self._d:
                self._d.move_to_end(key)
                return self._d[key]
        return None

    def put(self, key, value):
        with self._lock:
            self._d[key] = value
            while len(self._d) > self.size:
                self._d.popitem(last=False)


SAVED = Saved()
USAGE = {"requests": 0, "input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}


def _record(feature, usage):
    """Keep running token totals, and log each request, so cost can be watched in the app's logs."""
    if usage is None:
        return
    for k in ("input_tokens", "output_tokens", "cache_read_input_tokens"):
        USAGE[k] += int(getattr(usage, k, 0) or 0)
    USAGE["requests"] += 1
    log.info("ai %s: in=%s out=%s cache_read=%s", feature, usage.input_tokens, usage.output_tokens,
             getattr(usage, "cache_read_input_tokens", 0))


def create(feature, api=None, **params):
    """One Messages API call with the app's defaults: the model, refusal fallbacks routed by
    Anthropic, and errors turned into messages a visitor can read. Returns the response."""
    api = api or client()
    try:
        response = api.beta.messages.create(model=MODEL, betas=[FALLBACK_BETA], fallbacks="default",
                                            **params)
    except anthropic.RateLimitError:
        raise AIError("Too many requests at once. Try again in a minute.")
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
        raise AIError("The AI service isn't set up right now.")
    except anthropic.BadRequestError as e:
        log.warning("ai %s bad request: %s", feature, e.message)
        raise AIError("The AI service couldn't handle that request.")
    except anthropic.APIStatusError as e:
        raise AIError(f"The AI service had an error ({e.status_code}). Try again later.")
    except anthropic.APIConnectionError:
        raise AIError("Couldn't reach the AI service. Try again later.")
    _record(feature, getattr(response, "usage", None))
    if response.stop_reason == "refusal":
        raise AIError("That can't be answered here. Try asking about asteroids passing Earth.", billed=True)
    if response.stop_reason in ("max_tokens", "schema_enforcement_failed"):
        raise AIError("The answer came back incomplete. Try again.", billed=True)
    return response


def text_of(response):
    return " ".join(b.text for b in response.content if b.type == "text").strip()


def metered(kind, run):
    """Run one billed request under the daily limit for kind. A failure that never reached the
    model gives its place back."""
    if not BUDGET.take(kind):
        raise AIError("The app has used today's AI requests. It resets at midnight UTC.")
    try:
        return run()
    except AIError as e:
        if not e.billed:
            BUDGET.give_back(kind)
        raise
    except Exception:
        BUDGET.give_back(kind)
        raise
