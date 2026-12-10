"""How often one caller may use a page that needs no sign-in.

In memory on purpose: the API is a single uvicorn process (Dockerfile.backend
starts it with no --workers), so one dict sees every call. A restart forgets
the counts, which is harmless. If the API is ever run as several processes,
each one would count for itself and the real limit would be that many times
larger.

A whole school can sit behind one address. Set every limit for a class of
thirty, never for one child.
"""
from __future__ import annotations

from collections import OrderedDict
import ipaddress
import time
from typing import Any, Callable, Optional

# Every address costs a few hundred bytes; past this the oldest is forgotten.
MAX_CALLERS = 10_000


def _as_caller(address: Any) -> Optional[str]:
    """A network address in one spelling, or None when it is not one."""
    try:
        ip = ipaddress.ip_address(str(address or "").strip())
    except ValueError:
        return None
    if ip.version == 4:
        return str(ip)
    if ip.ipv4_mapped is not None:
        return str(ip.ipv4_mapped)
    # One home or phone is handed a whole /64, so its single addresses are
    # not separate callers: counting them apart would be no limit at all.
    return str(ipaddress.ip_network((int(ip), 64), strict=False))


def caller_address(request: Any) -> Optional[str]:
    """The address our own web server saw.

    nginx sets X-Real-IP to $remote_addr on every /api call, replacing
    whatever was sent. X-Forwarded-For is never read: nginx only appends to
    it, so its first entry is whatever the caller typed.

    None when nobody told us who is calling. Without X-Real-IP every call
    comes from nginx's own address, and counting those together would shut
    the form for everyone at once.
    """
    headers = getattr(request, "headers", None) or {}
    client = getattr(request, "client", None)
    seen = _as_caller(headers.get("x-real-ip"))
    if seen:
        return seen
    host = _as_caller(getattr(client, "host", None))
    if host is None or ipaddress.ip_network(host).is_private:
        return None
    return host


class RequestLimit:
    """At most `limit` per `window_seconds` for each caller."""

    def __init__(
        self,
        limit: int,
        window_seconds: float,
        max_callers: int = MAX_CALLERS,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.limit = limit
        self.window_seconds = window_seconds
        self.max_callers = max_callers
        self._clock = clock
        # caller -> [window start, used]; oldest window first.
        self._used: "OrderedDict[str, list]" = OrderedDict()

    def allow(self, caller: Optional[str], cost: int = 1) -> bool:
        if caller is None:
            return True
        now = self._clock()
        entry = self._used.get(caller)
        if entry is None or now - entry[0] >= self.window_seconds:
            self._used.pop(caller, None)
            while len(self._used) >= self.max_callers:
                self._used.popitem(last=False)
            entry = self._used[caller] = [now, 0]
        if entry[1] + cost > self.limit:
            return False
        entry[1] += cost
        return True

    def reset(self) -> None:
        self._used.clear()

    def __len__(self) -> int:
        return len(self._used)
