"""All model calls go through ask(): call, validate, retry, switch provider, fall back, and log.

Both Groq and Gemini offer an OpenAI-compatible API, so one client library serves both.
"""
import json
import os
import queue
import threading
import time
from datetime import datetime, timezone

import openai
from pydantic import BaseModel, ValidationError

from .data import CODE_DIR

LOG_FILE = CODE_DIR / "logs" / "calls.jsonl"
MAX_RETRIES = 2          # extra tries after an invalid answer
TIMEOUT_SECONDS = 30     # longest we wait for one model call, start to finish
# Free tiers limit requests per minute (Groq: 10). Leaving a gap between calls avoids most 429 errors.
MIN_GAP_SECONDS = {"groq": 6.5, "gemini": 4.5}
_last_call: dict[str, float] = {}


def _pace(provider: str) -> None:
    wait = _last_call.get(provider, 0) + MIN_GAP_SECONDS[provider] - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last_call[provider] = time.monotonic()


def provider_settings(provider: str) -> dict:
    """Model name, key and address for a provider. Model names can be changed in .env."""
    if provider == "groq":
        return {"model": os.environ.get("GROQ_MODEL") or "openai/gpt-oss-120b",
                "api_key": os.environ.get("GROQ_API_KEY"),
                "base_url": (os.environ.get("GROQ_BASE_URL") or "").rstrip("/") + "/openai/v1",
                "extra": {"reasoning_effort": "low"}}   # keeps token use inside the free limit
    return {"model": os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite",
            "api_key": os.environ.get("GEMINI_API_KEY"),
            "base_url": (os.environ.get("GEMINI_BASE_URL") or "").rstrip("/") + "/v1beta/openai/",
            "extra": {}}


def log(record: dict) -> None:
    """Append one line to the JSONL log. API keys are removed in case an error message echoes one."""
    LOG_FILE.parent.mkdir(exist_ok=True)
    line = json.dumps({"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), **record},
                      ensure_ascii=False, default=str)
    for name in ("GROQ_API_KEY", "GEMINI_API_KEY"):
        if os.environ.get(name):
            line = line.replace(os.environ[name], "[key removed]")
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def _call(provider: str, messages: list) -> tuple[str, dict]:
    s = provider_settings(provider)
    client = openai.OpenAI(api_key=s["api_key"], base_url=s["base_url"], max_retries=0, timeout=TIMEOUT_SECONDS)
    reply = client.chat.completions.create(model=s["model"], messages=messages, temperature=0,
                                           response_format={"type": "json_object"}, **s["extra"])
    usage = reply.usage
    tokens = {"prompt": usage.prompt_tokens, "completion": usage.completion_tokens} if usage else None
    return reply.choices[0].message.content or "", tokens


def _call_with_deadline(provider: str, messages: list) -> tuple[str, dict]:
    """Run _call but give up after TIMEOUT_SECONDS in total.

    The client's own timeout restarts every time a few bytes arrive, so a slow server can hold a call open
    far longer. Here the call runs in a background thread and we stop waiting at the deadline. The thread is
    a "daemon", so an abandoned call never stops the program from finishing.
    """
    done: queue.Queue = queue.Queue()

    def work():
        try:
            done.put((_call(provider, messages), None))
        except Exception as e:
            done.put((None, e))

    threading.Thread(target=work, daemon=True).start()
    try:
        result, error = done.get(timeout=TIMEOUT_SECONDS)
    except queue.Empty:
        raise TimeoutError(f"no answer within {TIMEOUT_SECONDS}s") from None
    if error:
        raise error
    return result


def ask(*, trace_id: str, agent: str, provider: str, system: str, user: str,
        schema: type[BaseModel], check=None, fallback) -> tuple[BaseModel, bool]:
    """Return (answer, used_fallback).

    check(answer) may return an error message to reject a well-formed but wrong answer.
    fallback() builds the answer from Python tool results when the models can't.
    """
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    retries, switched = 0, False
    while True:
        _pace(provider)
        started, text, tokens, error, provider_failed = time.time(), None, None, None, False
        timed_out = False
        try:
            text, tokens = _call_with_deadline(provider, messages)
            answer = schema.model_validate_json(text)
            error = check(answer) if check else None
        except ValidationError as e:
            error = f"invalid answer: {str(e)[:300]}"
        except openai.BadRequestError as e:
            error = f"bad request or unreadable JSON: {str(e)[:300]}"    # counts as a bad answer
        except Exception as e:                                             # 429, timeout, network, no key
            timed_out = isinstance(e, (TimeoutError, openai.APITimeoutError))
            error = f"{'timeout: ' if timed_out else ''}{type(e).__name__}: {str(e)[:300]}"
            provider_failed = True

        log({"trace_id": trace_id, "event": "model_call", "agent": agent, "provider": provider,
             "model": provider_settings(provider)["model"], "prompt": messages, "response": text, "tokens": tokens,
             "latency_s": round(time.time() - started, 2), "retries": retries, "switched_provider": switched,
             "timeout": timed_out, "error": error, "fallback_used": False})

        if error is None:
            return answer, False
        if provider_failed:
            if switched:
                break                                                      # both providers failed
            provider, switched = ("gemini" if provider == "groq" else "groq"), True
        else:
            if retries == MAX_RETRIES:
                break
            retries += 1
            if text:                                                       # tell the model what was wrong
                messages = messages[:2] + [{"role": "assistant", "content": text},
                                           {"role": "user", "content": f"Rejected: {error}. Send corrected JSON."}]

    log({"trace_id": trace_id, "event": "fallback", "agent": agent, "retries": retries, "error": error,
         "fallback_used": True})
    return fallback(), True
