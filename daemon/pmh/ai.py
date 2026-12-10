"""AI show planning with hard token limits.

Limits:
* per night: the "night" runs from ``reset_hour`` one day to the same hour the next;
* per song: one planning call may never use more than this.

Before a call we know (Anthropic: exact via count_tokens; others: a conservative
estimate) how many input tokens it sends, and we cap ``max_tokens`` so that
input + max output fits both limits. The worst case is reserved in the ledger
*before* the request goes out and settled with the provider's reported usage
afterwards, so even concurrent or failed calls cannot overshoot. If the
remaining budget is too small, no call is made and the free rule-based planner
is used instead.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import threading
import urllib.error
import urllib.request

from .planner import SYSTEM_PROMPT, build_prompt, plan_schema

log = logging.getLogger("pmh.ai")

MIN_OUTPUT = 1500  # below this a plan would likely be truncated: don't even try
MAX_OUTPUT = 12000


class BudgetError(Exception):
    pass


class TokenLedger:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()

    def _night_start(self, reset_hour: int, now: dt.datetime | None = None) -> str:
        now = now or dt.datetime.now()
        start = now.replace(hour=reset_hour, minute=0, second=0, microsecond=0)
        if now < start:
            start -= dt.timedelta(days=1)
        return start.isoformat(timespec="minutes")

    def _load(self, night: str) -> dict:
        try:
            with open(self.path) as f:
                d = json.load(f)
            if d.get("night") == night:
                return d
        except (OSError, ValueError):
            pass
        return {"night": night, "used": 0, "reserved": 0, "calls": []}

    def _save(self, d):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(d, f)
        os.replace(tmp, self.path)

    def status(self, nightly: int, reset_hour: int, now=None) -> dict:
        with self._lock:
            d = self._load(self._night_start(reset_hour, now))
        return {"night": d["night"], "used": d["used"], "reserved": d["reserved"], "limit": nightly,
                "remaining": max(0, nightly - d["used"] - d["reserved"]), "calls": d["calls"][-20:]}

    def reserve(self, amount: int, nightly: int, reset_hour: int, now=None) -> str:
        with self._lock:
            night = self._night_start(reset_hour, now)
            d = self._load(night)
            if d["used"] + d["reserved"] + amount > nightly:
                raise BudgetError("tonight's AI token limit is used up")
            d["reserved"] += amount
            self._save(d)
            return night

    def settle(self, night: str, reserved: int, actual: int, label: str, reset_hour: int):
        with self._lock:
            d = self._load(night)
            if d["night"] != night:  # the night rolled over mid-call; nothing to release
                return
            d["reserved"] = max(0, d["reserved"] - reserved)
            d["used"] += actual
            d["calls"].append({"t": dt.datetime.now().isoformat(timespec="seconds"), "song": label[:60], "tokens": actual})
            d["calls"] = d["calls"][-100:]
            self._save(d)


class Planner:
    """Calls the configured AI provider within the limits."""

    def __init__(self, data_dir: str, settings):
        self.settings = settings
        self.key_path = os.path.join(data_dir, "ai.key")
        self.ledger = TokenLedger(os.path.join(data_dir, "ai_usage.json"))

    # ------------------------------------------------------------------ key
    def key_set(self) -> bool:
        try:
            return os.path.getsize(self.key_path) > 8
        except OSError:
            return False

    def set_key(self, key: str):
        if key == "":
            try:
                os.remove(self.key_path)
            except FileNotFoundError:
                pass
            return
        if len(key) > 400 or any(c.isspace() for c in key):
            raise ValueError("that doesn't look like an API key")
        fd = os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(key)

    def _key(self) -> str:
        with open(self.key_path) as f:
            return f.read().strip()

    def enabled(self) -> bool:
        s = self.settings
        if s["ai_provider"] == "none":
            return False
        return self.key_set() or s["ai_provider"] == "openai" and s["ai_base_url"].startswith("http://")

    def status(self) -> dict:
        s = self.settings
        st = self.ledger.status(s["ai_nightly_tokens"], s["ai_reset_hour"])
        st.update(provider=s["ai_provider"], model=s["ai_model"], keySet=self.key_set(), perSong=s["ai_song_tokens"],
                  sdk=_anthropic_available())
        return st

    # ----------------------------------------------------------------- plan
    def plan(self, title: str, analysis: dict, layout) -> tuple[dict, int]:
        """Return (raw plan dict, tokens used). Raises BudgetError / RuntimeError."""
        s = self.settings
        user = build_prompt(title, analysis, layout)
        if s["ai_provider"] == "anthropic":
            return self._anthropic(title, user)
        if s["ai_provider"] == "openai":
            return self._openai(title, user)
        raise RuntimeError("AI is off")

    def _limits(self, input_tokens: int) -> int:
        """max_tokens that fits the per-song and nightly limits."""
        s = self.settings
        st = self.ledger.status(s["ai_nightly_tokens"], s["ai_reset_hour"])
        room = min(s["ai_song_tokens"], st["remaining"]) - input_tokens
        max_out = min(room, MAX_OUTPUT)
        if max_out < MIN_OUTPUT:
            raise BudgetError(f"not enough AI tokens left ({max(0, st['remaining'])} tonight, "
                              f"{s['ai_song_tokens']} per song; this song needs about {input_tokens + MIN_OUTPUT})")
        return max_out

    def _anthropic(self, title: str, user: str):
        try:
            import anthropic
        except ImportError as e:
            raise RuntimeError("Claude library not installed (Songs tab → Install song tools)") from e

        s = self.settings
        client = anthropic.Anthropic(api_key=self._key(), max_retries=1, timeout=120)
        model = s["ai_model"] or "claude-opus-5-5"
        messages = [{"role": "user", "content": user}]
        try:
            counted = client.messages.count_tokens(model=model, system=SYSTEM_PROMPT, messages=messages).input_tokens
        except anthropic.APIStatusError as e:
            raise RuntimeError(f"Claude API: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise RuntimeError("can't reach the Claude API") from e
        max_out = self._limits(counted)
        reserve = counted + max_out
        night = self.ledger.reserve(reserve, s["ai_nightly_tokens"], s["ai_reset_hour"])
        actual = reserve  # if anything goes wrong we keep the full reservation as spent
        try:
            kwargs = dict(
                model=model, max_tokens=max_out, system=SYSTEM_PROMPT, messages=messages,
                output_config={"effort": s["ai_effort"],
                               "format": {"type": "json_schema", "schema": plan_schema()}},
            )
            # No server-side refusal fallback on purpose: it would re-run the request on a
            # second model inside the same call, which could exceed the hard token cap.
            # A refusal here just means the free rule-based plan is used.
            resp = client.messages.create(**kwargs)
            u = resp.usage
            actual = (u.input_tokens or 0) + (u.output_tokens or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0) \
                + (getattr(u, "cache_read_input_tokens", 0) or 0)
            if resp.stop_reason == "refusal":
                raise RuntimeError("the model declined to plan this song")
            if resp.stop_reason == "max_tokens":
                raise RuntimeError("the plan didn't fit the per-song token limit")
            text = next((b.text for b in resp.content if b.type == "text"), "")
            return json.loads(text), actual
        except anthropic.RateLimitError as e:
            raise RuntimeError("Claude API rate limit; try again later") from e
        except anthropic.APIStatusError as e:
            actual = 0 if e.status_code in (400, 401, 403, 404) else actual
            raise RuntimeError(f"Claude API: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise RuntimeError("can't reach the Claude API") from e
        except ValueError as e:
            raise RuntimeError("the model's plan wasn't valid JSON") from e
        finally:
            self.ledger.settle(night, reserve, actual, title, s["ai_reset_hour"])

    def _openai(self, title: str, user: str):
        """Any OpenAI-compatible /chat/completions endpoint (OpenAI, Gemini, Ollama, ...)."""
        s = self.settings
        base = (s["ai_base_url"] or "https://api.openai.com/v1").rstrip("/")
        # no exact counter here: estimate high (about 3 characters per token) plus overhead
        est = (len(SYSTEM_PROMPT) + len(user) + len(json.dumps(plan_schema()))) // 3 + 200
        max_out = self._limits(est)
        reserve = est + max_out
        night = self.ledger.reserve(reserve, s["ai_nightly_tokens"], s["ai_reset_hour"])
        actual = reserve
        try:
            body = {
                "model": s["ai_model"] or "gpt-4.1-mini",
                "max_tokens": max_out,
                "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}],
                "response_format": {"type": "json_schema",
                                    "json_schema": {"name": "light_show_plan", "strict": True, "schema": plan_schema()}},
            }
            req = urllib.request.Request(base + "/chat/completions", data=json.dumps(body).encode(), method="POST")
            req.add_header("Content-Type", "application/json")
            if self.key_set():
                req.add_header("Authorization", "Bearer " + self._key())
            try:
                with urllib.request.urlopen(req, timeout=180) as r:
                    data = json.loads(r.read())
            except urllib.error.HTTPError as e:
                if e.code in (400, 401, 403, 404):
                    actual = 0
                raise RuntimeError(f"AI endpoint error {e.code}: {e.read()[:200].decode(errors='replace')}") from e
            except (urllib.error.URLError, TimeoutError) as e:
                raise RuntimeError(f"can't reach the AI endpoint: {e}") from e
            u = data.get("usage") or {}
            if u.get("total_tokens"):
                actual = int(u["total_tokens"])
            choice = (data.get("choices") or [{}])[0]
            if choice.get("finish_reason") == "length":
                raise RuntimeError("the plan didn't fit the per-song token limit")
            try:
                return json.loads(choice["message"]["content"]), actual
            except (KeyError, TypeError, ValueError) as e:
                raise RuntimeError("the model's plan wasn't valid JSON") from e
        finally:
            self.ledger.settle(night, reserve, actual, title, s["ai_reset_hour"])


def _anthropic_available() -> bool:
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False
