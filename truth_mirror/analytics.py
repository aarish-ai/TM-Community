"""Core Analytics Storage & Event Logger for Truth Mirror.

Provides database initialization, IP anonymization, telemetry logging,
and analytical aggregation queries for admin metrics and key health.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional


def anonymize_ip(ip: Optional[str]) -> str:
    """Mask IPv4 or IPv6 address for privacy preservation."""
    if not ip or not ip.strip():
        return "anonymous"
    clean_ip = ip.strip()
    if clean_ip in ("127.0.0.1", "localhost", "::1"):
        return "127.0.***.1"
    if "." in clean_ip:
        parts = clean_ip.split(".")
        if len(parts) == 4:
            return f"{parts[0]}.{parts[1]}.***.{parts[3]}"
        return "10.***.***.1"
    if ":" in clean_ip:
        parts = clean_ip.split(":")
        if len(parts) >= 2:
            return f"{parts[0]}:{parts[1]}:***"
        return "2001:***"
    return "anonymous"


def init_analytics_db(conn: sqlite3.Connection) -> None:
    """Initialize analytics and security schema tables in SQLite."""
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS analytics_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                user_identifier TEXT,
                anonymized_ip TEXT,
                claim_preview TEXT,
                verdict TEXT,
                latency REAL,
                is_cached INTEGER DEFAULT 0,
                key_name TEXT,
                error_details TEXT,
                metadata_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_analytics_event_type ON analytics_events(event_type);
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_analytics_created_at ON analytics_events(created_at);
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS admin_login_attempts (
                ip TEXT PRIMARY KEY,
                failed_count INTEGER NOT NULL DEFAULT 0,
                locked_until REAL NOT NULL DEFAULT 0,
                last_attempt REAL NOT NULL DEFAULT 0
            )
            """
        )


def log_event(
    conn: sqlite3.Connection,
    event_type: str,
    user_identifier: Optional[str] = None,
    ip: Optional[str] = None,
    claim_preview: Optional[str] = None,
    verdict: Optional[str] = None,
    latency: Optional[float] = None,
    is_cached: bool = False,
    key_name: Optional[str] = None,
    error_details: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> int:
    """Record a telemetry event into analytics_events table."""
    masked_ip = anonymize_ip(ip)
    meta_str = json.dumps(metadata) if metadata else None
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO analytics_events (
            event_type, user_identifier, anonymized_ip,
            claim_preview, verdict, latency, is_cached,
            key_name, error_details, metadata_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_type,
            user_identifier or "guest",
            masked_ip,
            claim_preview[:200] if claim_preview else None,
            verdict,
            latency,
            1 if is_cached else 0,
            key_name,
            error_details,
            meta_str,
        ),
    )
    conn.commit()
    return int(cursor.lastrowid)


def get_analytics_summary(conn: sqlite3.Connection) -> dict:
    """Aggregate high-level metrics for dashboard."""
    cursor = conn.cursor()

    # Total completed today
    cursor.execute(
        """
        SELECT COUNT(*), AVG(latency), SUM(is_cached)
        FROM analytics_events
        WHERE event_type = 'claim_completed'
          AND date(created_at, 'localtime') = date('now', 'localtime')
        """
    )
    row = cursor.fetchone()
    total_runs = row[0] or 0
    avg_speed = round(row[1] or 0.0, 2)
    cached_runs = row[2] or 0
    cache_hit_rate = round((cached_runs / total_runs * 100), 1) if total_runs > 0 else 0.0

    # Total failed today
    cursor.execute(
        """
        SELECT COUNT(*)
        FROM analytics_events
        WHERE event_type = 'claim_failed'
          AND date(created_at, 'localtime') = date('now', 'localtime')
        """
    )
    failed_runs = cursor.fetchone()[0] or 0

    # User activity today
    cursor.execute(
        """
        SELECT 
            SUM(CASE WHEN event_type = 'user_login' THEN 1 ELSE 0 END) as logins,
            SUM(CASE WHEN event_type = 'user_registered' THEN 1 ELSE 0 END) as signups
        FROM analytics_events
        WHERE date(created_at, 'localtime') = date('now', 'localtime')
        """
    )
    user_row = cursor.fetchone()
    total_logins = user_row[0] or 0
    total_signups = user_row[1] or 0

    # Verdict distribution
    cursor.execute(
        """
        SELECT verdict, COUNT(*) 
        FROM analytics_events 
        WHERE event_type = 'claim_completed' 
          AND date(created_at, 'localtime') = date('now', 'localtime')
        GROUP BY verdict
        """
    )
    verdict_counts = {r[0]: r[1] for r in cursor.fetchall() if r[0]}

    # Top claims today
    cursor.execute(
        """
        SELECT claim_preview, verdict, AVG(latency), is_cached, COUNT(*) as cnt
        FROM analytics_events
        WHERE event_type IN ('claim_completed', 'claim_failed')
          AND claim_preview IS NOT NULL
          AND date(created_at, 'localtime') = date('now', 'localtime')
        GROUP BY claim_preview
        ORDER BY cnt DESC
        LIMIT 10
        """
    )
    top_claims = [
        {
            "claim": r[0],
            "verdict": r[1] or "UNVERIFIED",
            "latency": round(r[2] or 0.0, 2),
            "is_cached": bool(r[3]),
            "count": r[4],
        }
        for r in cursor.fetchall()
    ]

    # Hourly traffic today (00..23 localtime)
    cursor.execute(
        """
        SELECT
            strftime('%H', created_at, 'localtime') as hr,
            SUM(CASE WHEN event_type = 'claim_completed' THEN 1 ELSE 0 END) as completed,
            SUM(CASE WHEN event_type = 'claim_failed' THEN 1 ELSE 0 END) as failed
        FROM analytics_events
        WHERE event_type IN ('claim_completed', 'claim_failed')
          AND date(created_at, 'localtime') = date('now', 'localtime')
        GROUP BY hr
        """
    )
    hour_map = {r[0]: (r[1] or 0, r[2] or 0) for r in cursor.fetchall() if r[0]}
    hourly_traffic_today = [
        {
            "hour": f"{h:02d}:00",
            "completed": hour_map.get(f"{h:02d}", (0, 0))[0],
            "failed": hour_map.get(f"{h:02d}", (0, 0))[1],
        }
        for h in range(24)
    ]

    # Recent user events stream (including claim_failed)
    cursor.execute(
        """
        SELECT created_at, event_type, user_identifier, anonymized_ip, claim_preview, verdict, latency, error_details
        FROM analytics_events
        ORDER BY id DESC
        LIMIT 20
        """
    )
    recent_events = [
        {
            "timestamp": r[0],
            "event_type": r[1],
            "user": r[2],
            "ip": r[3],
            "claim": r[4],
            "verdict": r[5],
            "latency": r[6],
            "error_details": r[7],
        }
        for r in cursor.fetchall()
    ]

    return {
        "total_runs_today": total_runs,
        "failed_runs_today": failed_runs,
        "avg_speed": avg_speed,
        "cache_hit_rate": cache_hit_rate,
        "active_users_today": total_logins + total_signups,
        "new_signups_today": total_signups,
        "returning_logins_today": total_logins,
        "verdict_distribution": verdict_counts,
        "top_claims": top_claims,
        "hourly_traffic_today": hourly_traffic_today,
        "recent_events": recent_events,
    }


def get_key_health_metrics(conn: sqlite3.Connection) -> dict:
    """Return live pool status, per-key error stats, and detailed error occurrences."""
    from truth_mirror.groq_router import get_groq_pool_status

    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            key_name,
            COUNT(*) as total_errors,
            SUM(CASE WHEN date(created_at, 'localtime') = date('now', 'localtime') THEN 1 ELSE 0 END) as errors_today,
            MAX(created_at) as last_error
        FROM analytics_events
        WHERE event_type = 'groq_key_error' AND key_name IS NOT NULL
        GROUP BY key_name
        """
    )
    db_stats: dict[str, dict[str, Any]] = {}
    for r in cursor.fetchall():
        db_stats[r[0]] = {
            "error_count": r[1] or 0,
            "errors_today": r[2] or 0,
            "last_error": r[3],
        }

    pool_status = get_groq_pool_status()
    keys_data: dict[str, dict[str, Any]] = {}
    for entry in pool_status:
        k_name = entry["key_name"]
        stat = db_stats.get(k_name, {})
        errors_today = stat.get("errors_today", 0)
        error_count = stat.get("error_count", 0)
        if entry["is_rate_limited"]:
            status = "rate_limited"
        elif errors_today > 0:
            status = "degraded"
        else:
            status = "operational"

        keys_data[k_name] = {
            "index": entry["index"],
            "role": entry["role"],
            "is_rate_limited": entry["is_rate_limited"],
            "cooldowns": entry["cooldowns"],
            "error_count": error_count,
            "errors_today": errors_today,
            "last_error": stat.get("last_error"),
            "status": status,
        }

    # Include any historical key names not currently in active pool
    for k_name, stat in db_stats.items():
        if k_name not in keys_data:
            keys_data[k_name] = {
                "index": 999,
                "role": "historical",
                "is_rate_limited": False,
                "cooldowns": [],
                "error_count": stat["error_count"],
                "errors_today": stat["errors_today"],
                "last_error": stat["last_error"],
                "status": "degraded" if stat["errors_today"] > 0 else "operational",
            }

    cursor.execute(
        """
        SELECT created_at, key_name, claim_preview, error_details
        FROM analytics_events
        WHERE event_type = 'groq_key_error'
        ORDER BY id DESC
        LIMIT 50
        """
    )
    error_log = [
        {
            "timestamp": r[0],
            "key_name": r[1],
            "claim_preview": r[2],
            "error_details": r[3],
        }
        for r in cursor.fetchall()
    ]

    total_keys = len(pool_status) if pool_status else len(keys_data)
    rate_limited_keys = sum(1 for v in keys_data.values() if v["is_rate_limited"])
    degraded_keys = sum(1 for v in keys_data.values() if not v["is_rate_limited"] and v["errors_today"] > 0)
    healthy_keys = max(0, total_keys - rate_limited_keys - degraded_keys)

    return {
        "keys": keys_data,
        "summary": {
            "total_keys": total_keys,
            "healthy_keys": healthy_keys,
            "rate_limited_keys": rate_limited_keys,
            "degraded_keys": degraded_keys,
            "errors_today": sum(v["errors_today"] for v in keys_data.values()),
            "total_errors": sum(v["error_count"] for v in keys_data.values()),
        },
        "error_log": error_log,
    }


def _read_cache_footprint(cache_db_path: Optional[str]) -> dict:
    """Safely read cache counts from CACHE_DB_PATH if present."""
    import os

    resolved = cache_db_path or os.environ.get("CACHE_DB_PATH", ".tm_cache.db")
    footprint: dict[str, Any] = {"cached_results": 0, "cached_evidence": 0, "by_temporal_type": {}}
    if not resolved or not os.path.exists(resolved):
        return footprint
    try:
        c_conn = sqlite3.connect(resolved, timeout=2.0)
        try:
            cur = c_conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='result_cache'")
            if cur.fetchone():
                cur.execute("SELECT COUNT(*) FROM result_cache")
                footprint["cached_results"] = cur.fetchone()[0] or 0
                cur.execute("SELECT COALESCE(temporal_type, 'unknown'), COUNT(*) FROM result_cache GROUP BY temporal_type")
                footprint["by_temporal_type"] = {r[0]: r[1] for r in cur.fetchall()}
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='cache'")
            if cur.fetchone():
                cur.execute("SELECT COUNT(*) FROM cache")
                footprint["cached_evidence"] = cur.fetchone()[0] or 0
        finally:
            c_conn.close()
    except Exception:
        pass
    return footprint


def get_overall_analytics(conn: sqlite3.Connection, cache_db_path: Optional[str] = None) -> dict:
    """Aggregate all-time metrics, daily claim volume, and user activity from existing tables."""
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT
            SUM(CASE WHEN event_type = 'claim_completed' THEN 1 ELSE 0 END) as completed,
            SUM(CASE WHEN event_type = 'claim_failed' THEN 1 ELSE 0 END) as failed,
            AVG(CASE WHEN event_type = 'claim_completed' THEN latency ELSE NULL END) as avg_lat,
            SUM(CASE WHEN event_type = 'claim_completed' THEN is_cached ELSE 0 END) as cached,
            SUM(CASE WHEN event_type IN ('claim_completed', 'claim_failed') AND COALESCE(user_identifier, 'guest') = 'guest' THEN 1 ELSE 0 END) as guest_claims,
            SUM(CASE WHEN event_type IN ('claim_completed', 'claim_failed') AND COALESCE(user_identifier, 'guest') != 'guest' THEN 1 ELSE 0 END) as auth_claims,
            SUM(CASE WHEN event_type = 'user_login' THEN 1 ELSE 0 END) as total_logins
        FROM analytics_events
        """
    )
    row = cursor.fetchone()
    completed = row[0] or 0
    failed = row[1] or 0
    total_attempts = completed + failed
    avg_speed = round(row[2] or 0.0, 2)
    cached = row[3] or 0
    cache_hit_rate = round((cached / completed * 100), 1) if completed > 0 else 0.0
    success_rate = round((completed / total_attempts * 100), 1) if total_attempts > 0 else 0.0
    guest_claims = row[4] or 0
    auth_claims = row[5] or 0
    total_logins = row[6] or 0

    cursor.execute(
        """
        SELECT
            date(created_at, 'localtime') as day,
            SUM(CASE WHEN event_type = 'claim_completed' THEN 1 ELSE 0 END) as completed,
            SUM(CASE WHEN event_type = 'claim_failed' THEN 1 ELSE 0 END) as failed
        FROM analytics_events
        WHERE event_type IN ('claim_completed', 'claim_failed')
        GROUP BY day
        ORDER BY day ASC
        """
    )
    daily_claims = [
        {"date": r[0], "completed": r[1] or 0, "failed": r[2] or 0}
        for r in cursor.fetchall()
        if r[0]
    ]

    cursor.execute(
        """
        SELECT verdict, COUNT(*)
        FROM analytics_events
        WHERE event_type = 'claim_completed'
        GROUP BY verdict
        """
    )
    verdict_counts = {r[0]: r[1] for r in cursor.fetchall() if r[0]}

    cursor.execute(
        """
        SELECT claim_preview, verdict, AVG(latency), is_cached, COUNT(*) as cnt
        FROM analytics_events
        WHERE event_type IN ('claim_completed', 'claim_failed') AND claim_preview IS NOT NULL
        GROUP BY claim_preview
        ORDER BY cnt DESC
        LIMIT 15
        """
    )
    top_claims = [
        {
            "claim": r[0],
            "verdict": r[1] or "UNVERIFIED",
            "latency": round(r[2] or 0.0, 2),
            "is_cached": bool(r[3]),
            "count": r[4],
        }
        for r in cursor.fetchall()
    ]

    total_users = 0
    verified_users = 0
    users_list: list[dict] = []
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'")
    if cursor.fetchone():
        cursor.execute(
            """
            SELECT
                u.email,
                u.is_verified,
                u.created_at,
                MAX(CASE WHEN e.event_type = 'user_login' THEN e.created_at ELSE NULL END) as last_login,
                SUM(CASE WHEN e.event_type = 'user_login' THEN 1 ELSE 0 END) as login_count,
                SUM(CASE WHEN e.event_type IN ('claim_completed', 'claim_failed') THEN 1 ELSE 0 END) as claims_run,
                AVG(CASE WHEN e.event_type = 'claim_completed' THEN e.latency ELSE NULL END) as avg_lat
            FROM users u
            LEFT JOIN analytics_events e ON LOWER(e.user_identifier) = LOWER(u.email)
            GROUP BY u.id, u.email, u.is_verified, u.created_at
            ORDER BY claims_run DESC, u.created_at DESC
            """
        )
        for r in cursor.fetchall():
            is_ver = bool(r[1])
            total_users += 1
            if is_ver:
                verified_users += 1
            users_list.append(
                {
                    "email": r[0],
                    "is_verified": is_ver,
                    "created_at": r[2],
                    "last_login": r[3],
                    "login_count": r[4] or 0,
                    "claims_run": r[5] or 0,
                    "avg_latency": round(r[6] or 0.0, 2),
                }
            )

    return {
        "overview": {
            "total_claims_completed": completed,
            "total_claims_failed": failed,
            "success_rate": success_rate,
            "avg_speed": avg_speed,
            "cache_hit_rate": cache_hit_rate,
            "guest_claims": guest_claims,
            "authenticated_claims": auth_claims,
            "total_logins": total_logins,
            "total_users": total_users,
            "verified_users": verified_users,
            "unverified_users": max(0, total_users - verified_users),
        },
        "daily_claims": daily_claims,
        "verdict_distribution": verdict_counts,
        "top_claims": top_claims,
        "users": users_list,
        "cache_footprint": _read_cache_footprint(cache_db_path),
    }
