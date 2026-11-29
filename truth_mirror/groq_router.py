"""
Centralized Groq model routing configuration.
All Groq model strings are defined here — never hardcoded in other files.
Fallback Chain for Analysis: 70b-versatile -> 70b-specdec -> qwen-2.5-32b -> 8b-instant
"""

import os
import logging
import sqlite3
import time
from typing import Optional
import requests
from dotenv import load_dotenv
load_dotenv()

from truth_mirror.analytics import log_event

logger = logging.getLogger(__name__)

# Connection pooling for synchronous requests
_session = requests.Session()

from truth_mirror.model_config import (
    GROQ_SIMPLE_MODEL,
    GROQ_SIMPLE_FALLBACK,
    GROQ_ANALYSIS_PRIMARY,
    GROQ_ANALYSIS_FALLBACK_1,
    GROQ_ANALYSIS_FALLBACK_2,
    GROQ_ANALYSIS_FALLBACK_3,
)

# Model metadata for logging
GROQ_MODEL_LABELS = {
    GROQ_SIMPLE_MODEL:        "gpt-oss-20b (simple tasks)",
    GROQ_SIMPLE_FALLBACK:     "gpt-oss-20b (simple fallback)",
    GROQ_ANALYSIS_PRIMARY:    "gpt-oss-120b (analysis)",
    GROQ_ANALYSIS_FALLBACK_1: "qwen3.8-27b (analysis fallback 1)",
    GROQ_ANALYSIS_FALLBACK_2: "qwen3.6-27b (analysis fallback 2)",
    GROQ_ANALYSIS_FALLBACK_3: "gpt-oss-20b (analysis fallback 3 — quality reduced)",
}

def get_model_label(model_id: str) -> str:
    return GROQ_MODEL_LABELS.get(model_id, model_id)

# ── GROQ KEY MANAGEMENT ───────────────────────────────────────────────

import threading
from truth_mirror.rate_limiter import llm_sync_limiter

_cooldown_lock = threading.RLock()
_key_model_cooldowns: dict[tuple[str, str], float] = {}


def reset_groq_cooldowns() -> None:
    """Clear all recorded per-(key, model) cooldowns."""
    with _cooldown_lock:
        _key_model_cooldowns.clear()


def _is_key_on_cooldown(api_key: str, model_name: str, now: float | None = None) -> bool:
    current = time.time() if now is None else now
    with _cooldown_lock:
        return _key_model_cooldowns.get((api_key, model_name), 0.0) > current


def _set_key_cooldown(api_key: str, model_name: str, cooldown_sec: float) -> None:
    with _cooldown_lock:
        _key_model_cooldowns[(api_key, model_name)] = time.time() + cooldown_sec


def get_groq_pool_status(now: float | None = None) -> list[dict]:
    """Return a secret-free status snapshot for every configured Groq API key."""
    keys = get_groq_keys()
    if not keys:
        return []

    _, paid_key = split_groq_keys(keys)
    current = time.time() if now is None else now

    with _cooldown_lock:
        cooldown_items = list(_key_model_cooldowns.items())

    pool: list[dict] = []
    for idx, api_key in enumerate(keys, 1):
        active_cooldowns = []
        for (cd_key, model_name), expires_at in cooldown_items:
            if cd_key == api_key and expires_at > current:
                active_cooldowns.append(
                    {
                        "model": model_name,
                        "model_label": get_model_label(model_name),
                        "remaining_seconds": max(1, int(round(expires_at - current))),
                    }
                )
        active_cooldowns.sort(key=lambda item: item["remaining_seconds"], reverse=True)
        pool.append(
            {
                "key_name": f"Key {idx}",
                "index": idx,
                "role": "paid_fallback" if paid_key is not None and api_key == paid_key else "free",
                "is_rate_limited": len(active_cooldowns) > 0,
                "cooldowns": active_cooldowns,
            }
        )
    return pool


def get_groq_keys() -> list[str]:
    """
    Returns ordered list of Groq API keys.
    Prefers comma-separated GROQ_API_KEYS (with the last key treated as the paid key).
    Falls back to GROQ_API_KEY_1..GROQ_API_KEY_10 and GROQ_API_KEY.
    Deduplicates while preserving order.
    """
    raw_pool = os.getenv("GROQ_API_KEYS", "").strip()
    candidates: list[str] = []

    if raw_pool:
        candidates.extend(k.strip() for k in raw_pool.split(",") if k.strip())
    else:
        for i in range(1, 11):
            val = os.getenv(f"GROQ_API_KEY_{i}", "").strip()
            if val:
                candidates.append(val)
        single = os.getenv("GROQ_API_KEY", "").strip()
        if single:
            candidates.append(single)

    keys: list[str] = []
    seen: set[str] = set()
    for k in candidates:
        if k not in seen:
            keys.append(k)
            seen.add(k)
    return keys


def split_groq_keys(keys: list[str] | None = None) -> tuple[list[str], str | None]:
    """
    Split keys into (free_keys, paid_key).
    The last key in the list is reserved as the paid fallback key when >1 key exists.
    If only 1 key exists, it is returned in free_keys with paid_key=None.
    """
    resolved = keys if keys is not None else get_groq_keys()
    if not resolved:
        return [], None
    if len(resolved) == 1:
        return [resolved[0]], None
    return resolved[:-1], resolved[-1]


def _prepare_payload_for_model(payload_template: dict, model_name: str) -> dict:
    """Copy payload template, set model, and strip response_format for Qwen models."""
    payload = dict(payload_template)
    payload["model"] = model_name
    if "qwen" in model_name.lower():
        payload.pop("response_format", None)
    return payload


def call_groq_with_key_rotation(
    payload: dict,
    timeout: int = 60,
    log_prefix: str = "[GroqRouter]",
    current_claim: Optional[str] = None,
    db_conn: Optional[sqlite3.Connection] = None,
    keys_override: list[str] | None = None,
    allow_backoff_sleep: bool = False,
) -> tuple[str | None, str]:
    """
    Makes a Groq API call for a single model, trying each provided/configured key in order.
    Cooldowns are tracked per (api_key, model).
    """
    keys = keys_override if keys_override is not None else get_groq_keys()
    if not keys:
        logger.error(f"{log_prefix} No Groq API keys available.")
        return None, "failed"

    model_name = payload.get("model", "unknown")

    def _record_key_error(k_name: str, err: str) -> None:
        try:
            if db_conn is not None:
                log_event(
                    db_conn,
                    event_type="groq_key_error",
                    key_name=k_name,
                    claim_preview=current_claim,
                    error_details=err,
                )
            else:
                from truth_mirror.db import get_db
                conn = get_db()
                try:
                    log_event(
                        conn,
                        event_type="groq_key_error",
                        key_name=k_name,
                        claim_preview=current_claim,
                        error_details=err,
                    )
                finally:
                    conn.close()
        except Exception as log_err:
            logger.warning(f"{log_prefix} Failed to log key telemetry: {log_err}")

    while True:
        current_time = time.time()
        available_keys = [
            k for k in keys if not _is_key_on_cooldown(k, model_name, now=current_time)
        ]

        if not available_keys:
            if allow_backoff_sleep:
                with _cooldown_lock:
                    wait_times = [
                        _key_model_cooldowns.get((k, model_name), current_time) - current_time
                        for k in keys
                    ]
                min_wait = min(wait_times)
                if 0 < min_wait <= 60:
                    logger.info(f"{log_prefix} All keys on cooldown for {model_name}. Sleeping {min_wait:.1f}s.")
                    time.sleep(min_wait + 0.1)
                    continue
            logger.warning(
                f"{log_prefix} All {len(keys)} keys on cooldown for model {get_model_label(model_name)}."
            )
            return None, "rate_limited"

        all_rate_limited = True
        full_keys = get_groq_keys() if keys_override is not None else keys
        for key_index, api_key in enumerate(available_keys, 1):
            key_num = full_keys.index(api_key) + 1 if api_key in full_keys else key_index
            key_label = f"Key {key_num}"
            try:
                logger.info(
                    f"{log_prefix} Trying model={get_model_label(model_name)} "
                    f"key={key_index}/{len(available_keys)}"
                )

                llm_sync_limiter.wait()

                response = _session.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                    timeout=timeout,
                )

                if response.status_code == 429:
                    retry_after = response.headers.get("Retry-After")
                    try:
                        cooldown_sec = float(retry_after) if retry_after else 60.0
                    except ValueError:
                        cooldown_sec = 60.0

                    _set_key_cooldown(api_key, model_name, cooldown_sec)
                    logger.warning(
                        f"{log_prefix} Key rate limited (429) for model {get_model_label(model_name)}. "
                        f"Cooldown: {cooldown_sec}s."
                    )
                    _record_key_error(key_label, f"HTTP 429 Rate Limited (cooldown: {cooldown_sec}s)")
                    continue

                if response.status_code != 200:
                    safe_err_preview = (response.text or "")[:120].replace("\n", " ").strip()
                    logger.warning(
                        f"{log_prefix} Key returned HTTP {response.status_code} for model {model_name}"
                    )
                    all_rate_limited = False
                    _record_key_error(key_label, f"HTTP {response.status_code}: {safe_err_preview}")
                    continue

                content = response.json()["choices"][0]["message"]["content"]
                logger.info(f"{log_prefix} Success with key, model={get_model_label(model_name)}")
                return content, "success"

            except Exception as e:
                logger.warning(f"{log_prefix} Key exception for model {model_name}: {e}")
                all_rate_limited = False
                _record_key_error(key_label, f"Exception: {e}")

        if all_rate_limited and allow_backoff_sleep:
            continue

        if not all_rate_limited:
            logger.error(
                f"{log_prefix} All keys failed (non-rate-limit errors) for model {model_name}."
            )
        return (None, "rate_limited") if all_rate_limited else (None, "failed")


def call_groq_with_model_fallback(
    models: list[str],
    payload_template: dict,
    timeout: int = 60,
    log_prefix: str = "[GroqRouter]",
    current_claim: Optional[str] = None,
    db_conn: Optional[sqlite3.Connection] = None,
) -> tuple[str | None, str, str | None]:
    """
    Model-first routing across free keys, reserving the last (paid) key as fallback:
      1. Primary model across all free keys
      2. Fallback model (models[1], if any) across all free keys
      3. Primary model on paid key (if present)
      4. Fallback model on paid key (if present)
      5. Any extra models (models[2:]) across free keys, then paid key
    Returns (content, status, model_used).
    """
    if not models:
        return None, "failed", None

    keys = get_groq_keys()
    if not keys:
        logger.error(f"{log_prefix} No Groq API keys available.")
        return None, "failed", None

    free_keys, paid_key = split_groq_keys(keys)

    primary_model = models[0]
    fallback_model = models[1] if len(models) > 1 else None
    extra_models = models[2:] if len(models) > 2 else []

    attempts: list[tuple[str, list[str]]] = []
    if free_keys:
        attempts.append((primary_model, free_keys))
        if fallback_model and fallback_model != primary_model:
            attempts.append((fallback_model, free_keys))

    if paid_key:
        attempts.append((primary_model, [paid_key]))
        if fallback_model and fallback_model != primary_model:
            attempts.append((fallback_model, [paid_key]))

    for extra in extra_models:
        if free_keys:
            attempts.append((extra, free_keys))
        if paid_key:
            attempts.append((extra, [paid_key]))

    last_status = "failed"
    for model_name, key_slice in attempts:
        payload = _prepare_payload_for_model(payload_template, model_name)
        content, status = call_groq_with_key_rotation(
            payload=payload,
            timeout=timeout,
            log_prefix=log_prefix,
            current_claim=current_claim,
            db_conn=db_conn,
            keys_override=key_slice,
            allow_backoff_sleep=False,
        )
        if status == "success" and content is not None:
            return content, "success", model_name
        last_status = status

    return None, last_status, None
