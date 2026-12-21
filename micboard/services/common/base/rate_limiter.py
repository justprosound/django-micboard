import hashlib
import logging
import math
import time
from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar, cast

from django.core.cache import cache

logger = logging.getLogger(__name__)
_CallableT = TypeVar("_CallableT", bound=Callable[..., Any])


def _endpoint_scope(instance: Any) -> str:
    """Return an opaque stable scope for one remote API endpoint."""
    api_client = getattr(instance, "api_client", instance)
    base_url = getattr(api_client, "base_url", None)
    if isinstance(base_url, str) and base_url:
        normalized_url = base_url.rstrip("/")
        return hashlib.sha256(normalized_url.encode()).hexdigest()[:16]
    return f"instance-{id(instance)}"


def rate_limit(*, calls_per_second: float = 10.0) -> Callable[[_CallableT], _CallableT]:
    """Rate-limit calls to a decorated client method through the shared cache."""

    def _decorator(func: _CallableT) -> _CallableT:
        @wraps(func)
        def _wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
            cache_key = (
                f"rate_limit_{self.__class__.__name__}_{func.__name__}_{_endpoint_scope(self)}"
            )
            min_interval = 1.0 / calls_per_second

            # One slot per interval, claimed with an atomic add: workers in separate processes
            # cannot share a slot the way they could by reading a last-call time and writing it.
            # shortcut: a call just after a slot boundary may follow one just before it, so two
            # calls can land closer than `min_interval`; the average rate holds. Use a token
            # bucket if a vendor needs strict spacing.
            while True:
                now = time.time()
                slot = int(now / min_interval)
                # Only False means another worker took the slot; None is a cache that ignores
                # its outage, and waiting for a slot it can never grant would stall every call.
                if (
                    cache.add(f"{cache_key}_{slot}", 1, timeout=math.ceil(min_interval) + 1)
                    is not False
                ):
                    break
                sleep_time = (slot + 1) * min_interval - now
                logger.debug("Rate limiting %s: sleeping %.3fs", func.__name__, sleep_time)
                time.sleep(max(sleep_time, 0.0))
            return func(self, *args, **kwargs)

        return cast(_CallableT, _wrapper)

    return _decorator
