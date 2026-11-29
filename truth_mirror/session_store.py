"""truth_mirror/session_store.py
Persistent Session Store supporting Redis with seamless fallback to thread-safe in-memory store.
Findings addressed: C-03, L-02.
"""

import json
import logging
import os
import secrets
import threading
import time
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

DEFAULT_IDLE_TTL = 86400  # 24 hours
DEFAULT_MAX_TTL = 604800  # 7 days


class SessionStore:
    """Session store with Redis backend and thread-safe in-memory fallback.

    Enforces both idle TTL (sliding window) and maximum absolute TTL (from creation).
    """

    def __init__(
        self,
        redis_url: Optional[str] = None,
        idle_ttl: int = DEFAULT_IDLE_TTL,
        max_ttl: int = DEFAULT_MAX_TTL,
    ):
        self.idle_ttl = int(idle_ttl)
        self.max_ttl = int(max_ttl)
        self._lock = threading.Lock()
        self._sessions: Dict[str, Dict[str, Any]] = {}
        self._redis = None

        target_url = redis_url if redis_url is not None else os.environ.get("REDIS_URL")
        if target_url:
            try:
                import redis

                client = redis.from_url(
                    target_url,
                    decode_responses=True,
                    socket_connect_timeout=2.0,
                    socket_timeout=2.0,
                )
                client.ping()
                self._redis = client
                logger.info(f"Connected to Redis session store at {target_url}")
            except Exception as e:
                logger.warning(
                    f"Could not connect to Redis at {target_url}: {e}. "
                    "Falling back to thread-safe in-memory session store."
                )
                self._redis = None
        else:
            logger.info("No REDIS_URL configured; using in-memory session store.")

    @property
    def is_redis(self) -> bool:
        """Return True if Redis backend is actively connected."""
        return self._redis is not None

    def create_session(self, user_id_or_email: str) -> str:
        """Create a new session token for the user.

        Returns a cryptographically secure token string.
        """
        token = secrets.token_urlsafe(32)
        now = time.time()

        if self._redis:
            try:
                session_data = json.dumps(
                    {
                        "user": user_id_or_email,
                        "created_at": now,
                        "last_activity": now,
                    }
                )
                ttl = min(self.idle_ttl, self.max_ttl)
                pipe = self._redis.pipeline()
                pipe.set(f"session:{token}", session_data, ex=ttl)
                pipe.sadd(f"user_sessions:{user_id_or_email}", token)
                pipe.expire(f"user_sessions:{user_id_or_email}", self.max_ttl)
                pipe.execute()
                return token
            except Exception as e:
                logger.warning(f"Redis create_session failed: {e}; falling back to memory")

        with self._lock:
            self._sessions[token] = {
                "user": user_id_or_email,
                "created_at": now,
                "last_activity": now,
            }
        return token

    def validate_session(self, token: str) -> Optional[str]:
        """Validate token and refresh sliding idle TTL.

        Returns user_id_or_email if valid and not expired; None otherwise.
        """
        if not token or not isinstance(token, str):
            return None

        now = time.time()

        if self._redis:
            try:
                raw = self._redis.get(f"session:{token}")
                if not raw:
                    return None
                session = json.loads(raw)
                created_at = float(session.get("created_at", 0))
                last_activity = float(session.get("last_activity", 0))
                user = session.get("user")

                if not user:
                    return None

                # Check idle TTL and absolute max TTL
                if (now - last_activity > self.idle_ttl) or (now - created_at > self.max_ttl):
                    self.revoke_session(token)
                    return None

                remaining_max = int((created_at + self.max_ttl) - now)
                if remaining_max <= 0:
                    self.revoke_session(token)
                    return None

                new_ttl = min(self.idle_ttl, remaining_max)
                session["last_activity"] = now
                self._redis.set(f"session:{token}", json.dumps(session), ex=new_ttl)
                return str(user)
            except Exception as e:
                logger.warning(f"Redis validate_session failed: {e}; falling back to memory")

        with self._lock:
            session = self._sessions.get(token)
            if not session:
                return None
            created_at = float(session.get("created_at", 0))
            last_activity = float(session.get("last_activity", 0))
            user = session.get("user")

            if (now - last_activity > self.idle_ttl) or (now - created_at > self.max_ttl):
                del self._sessions[token]
                return None

            session["last_activity"] = now
            return str(user)

    def revoke_session(self, token: str) -> bool:
        """Revoke a single session token. Returns True if found and revoked."""
        if not token or not isinstance(token, str):
            return False

        if self._redis:
            try:
                raw = self._redis.get(f"session:{token}")
                if raw:
                    try:
                        session = json.loads(raw)
                        user = session.get("user")
                        if user:
                            self._redis.srem(f"user_sessions:{user}", token)
                    except Exception:
                        pass
                deleted = self._redis.delete(f"session:{token}")
                return bool(deleted > 0)
            except Exception as e:
                logger.warning(f"Redis revoke_session failed: {e}; falling back to memory")

        with self._lock:
            if token in self._sessions:
                del self._sessions[token]
                return True
            return False

    def revoke_all_user_sessions(self, user_id_or_email: str) -> int:
        """Revoke all active sessions for a given user identifier."""
        if not user_id_or_email:
            return 0

        if self._redis:
            try:
                tokens = self._redis.smembers(f"user_sessions:{user_id_or_email}")
                if not tokens:
                    return 0
                pipe = self._redis.pipeline()
                for t in tokens:
                    pipe.delete(f"session:{t}")
                pipe.delete(f"user_sessions:{user_id_or_email}")
                res = pipe.execute()
                # res[:-1] are delete results for individual sessions
                return sum(res[:-1]) if res else 0
            except Exception as e:
                logger.warning(f"Redis revoke_all_user_sessions failed: {e}; falling back to memory")

        with self._lock:
            matched = [
                token for token, data in self._sessions.items()
                if data.get("user") == user_id_or_email
            ]
            for token in matched:
                del self._sessions[token]
            return len(matched)
