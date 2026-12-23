from app.rate_limit import SlidingWindowLimiter


def test_sliding_window_limits_per_client_and_expires():
    limiter = SlidingWindowLimiter(limit=2, window_seconds=60)
    assert limiter.allow("one", now=100) == (True, 0)
    assert limiter.allow("one", now=101) == (True, 0)
    assert limiter.allow("one", now=102) == (False, 59)
    assert limiter.allow("two", now=102) == (True, 0)
    assert limiter.allow("one", now=160) == (True, 0)
