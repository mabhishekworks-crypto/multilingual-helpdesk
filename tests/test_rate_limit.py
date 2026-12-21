"""Rate limiter logic. Uses a fake clock, so no real waiting and no app needed."""
import pytest

from app.services.rate_limit import RateLimiter


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make(limit=3, window=60.0):
    clock = FakeClock()
    return RateLimiter(limit, window, clock=clock), clock


def test_allows_up_to_the_limit_then_blocks():
    rl, _ = make(limit=3)
    assert [rl.check("a") for _ in range(3)] == [0.0, 0.0, 0.0]
    assert rl.check("a") > 0


def test_wait_time_is_when_the_oldest_hit_expires():
    rl, clock = make(limit=2, window=60)
    rl.check("a")          # t=0
    clock.t = 10
    rl.check("a")          # t=10
    clock.t = 20
    assert rl.check("a") == pytest.approx(40)   # oldest hit (t=0) expires at t=60


def test_allowed_again_after_the_window():
    rl, clock = make(limit=1, window=60)
    rl.check("a")
    assert rl.check("a") > 0
    clock.t = 60
    assert rl.check("a") == 0.0


def test_keys_are_independent():
    rl, _ = make(limit=1)
    assert rl.check("10.0.0.1") == 0.0
    assert rl.check("10.0.0.2") == 0.0   # a different client is not blocked by the first
    assert rl.check("10.0.0.1") > 0


def test_retry_after_does_not_record_a_hit():
    rl, _ = make(limit=1)
    for _ in range(5):
        assert rl.retry_after("a") == 0.0   # checking alone never uses up the allowance
    rl.hit("a")
    assert rl.retry_after("a") > 0


def test_failed_only_pattern_used_by_sign_in():
    # sign-in checks retry_after first and only records failures with hit()
    rl, _ = make(limit=2)
    rl.hit("a")                            # one failed attempt
    assert rl.retry_after("a") == 0.0      # still allowed
    rl.hit("a")                            # second failure
    assert rl.retry_after("a") > 0         # now blocked
    # a successful sign-in never calls hit(), so it is never blocked by earlier typos
    rl2, _ = make(limit=2)
    assert rl2.retry_after("b") == 0.0


def test_rejects_invalid_limit():
    with pytest.raises(ValueError):
        RateLimiter(0)
