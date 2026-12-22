"""Public-demo protection: per-IP rate limit, daily spend cap, optional passcode."""
import hmac
import os
import threading
import time
from collections import defaultdict, deque
from datetime import date

PER_IP_PER_HOUR = int(os.environ.get("RATE_LIMIT_PER_HOUR", "10"))
DAILY_BUDGET_USD = float(os.environ.get("DAILY_BUDGET_USD", "2.00"))
PASSCODE = os.environ.get("DEMO_PASSCODE", "")

# shortcut: state is in memory, so it resets on restart and is per-instance; move to Redis if you scale out.
_lock = threading.Lock()
_hits: dict[str, deque] = defaultdict(deque)
_spent = {"day": date.today(), "usd": 0.0}


def client_ip(headers, peer: str | None) -> str:
    # The host's proxy appends the real client address as the last X-Forwarded-For entry;
    # earlier entries are client-controlled and must not be trusted.
    fwd = headers.get("x-forwarded-for", "")
    return fwd.split(",")[-1].strip() if fwd else (peer or "unknown")


def allow(ip: str, now: float | None = None) -> bool:
    now = now or time.time()
    with _lock:
        q = _hits[ip]
        while q and q[0] < now - 3600:
            q.popleft()
        if len(q) >= PER_IP_PER_HOUR:
            return False
        q.append(now)
        return True


def _roll() -> None:
    if _spent["day"] != date.today():
        _spent.update(day=date.today(), usd=0.0)


def budget_left() -> float:
    with _lock:
        _roll()
        return max(0.0, DAILY_BUDGET_USD - _spent["usd"])


def record_spend(usd: float) -> None:
    with _lock:
        _roll()
        _spent["usd"] += usd


def passcode_ok(given: str | None) -> bool:
    return not PASSCODE or hmac.compare_digest((given or "").encode(), PASSCODE.encode())
