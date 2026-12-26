"""Two-button spaced repetition scheduler (Anki-style «Снова» / «Хорошо»).

The defaults mirror Anki's SM-2 deck preset for the two buttons Again/Good
(``learn steps = 1m 10m``, ``relearn steps = 10m``, graduating interval 1 day,
starting ease 2.5, Again ease penalty -0.2 down to 1.3, lapse multiplier 0.0
with a 1-day minimum, hard multiplier 1.2, maximum interval 36500 days).
Unlike Anki, intervals are not fuzzed: the schedule is deterministic.

States:
    new         — card has never been answered
    learning    — first/second learning step (``remaining_steps`` 2 or 1)
    review      — graduated; interval grows on every «Хорошо»
    relearning  — lapsed review card on the 10-minute relearning step; the
                  reserved next review interval is kept in ``interval_days``

Only two ratings exist: ``again`` and ``good``.  Every answer increments
``reps``, exactly like Anki's normal study state.
"""
from __future__ import annotations

import math

DAY_MS = 86_400_000
MINUTE_MS = 60_000

LEARN_STEPS_MINUTES = (1, 10)
RELEARN_STEPS_MINUTES = (10,)
LEARN_STEPS_MS = tuple(minutes * MINUTE_MS for minutes in LEARN_STEPS_MINUTES)
RELEARN_STEPS_MS = tuple(minutes * MINUTE_MS for minutes in RELEARN_STEPS_MINUTES)
GRADUATING_INTERVAL_DAYS = 1

DEFAULT_EASE = 2.5
MIN_EASE = 1.3
EASE_AGAIN_PENALTY = 0.2
HARD_MULTIPLIER = 1.2
INTERVAL_MULTIPLIER = 1.0
MAX_INTERVAL_DAYS = 36_500
LAPSE_MULTIPLIER = 0.0
MIN_LAPSE_INTERVAL_DAYS = 1

STATE_NEW = "new"
STATE_LEARNING = "learning"
STATE_REVIEW = "review"
STATE_RELEARNING = "relearning"
STATES = (STATE_NEW, STATE_LEARNING, STATE_REVIEW, STATE_RELEARNING)

AGAIN = "again"
GOOD = "good"
RATINGS = (AGAIN, GOOD)


def _round_half_up(value: float) -> int:
    """Round like Rust's f32::round(): halves go away from zero."""
    return int(math.floor(value + 0.5))


def _plural_ru(n: int, one: str, few: str, many: str) -> str:
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def format_minutes(minutes: float) -> str:
    n = max(1, _round_half_up(float(minutes)))
    return f"{n} мин"


def format_interval(days: float) -> str:
    """Human interval label in Russian, e.g. «10 мин», «3 дня», «2 месяца»."""
    days = float(days)
    if days <= 0:
        return "0 мин"
    if days < 1:
        return format_minutes(days * 24 * 60)
    if days < 31:
        n = max(1, _round_half_up(days))
        return f"{n} {_plural_ru(n, 'день', 'дня', 'дней')}"
    if days < 365:
        months = max(1, _round_half_up(days / 30.4375))
        return f"{months} {_plural_ru(months, 'месяц', 'месяца', 'месяцев')}"
    years = max(1, _round_half_up(days / 365.25))
    return f"{years} {_plural_ru(years, 'год', 'года', 'лет')}"


def _constrain_days(value: float, minimum: int, maximum: int = MAX_INTERVAL_DAYS) -> int:
    """Apply the interval multiplier, round and clamp to [minimum, maximum]."""
    maximum = max(1, int(maximum))
    minimum = max(1, min(int(minimum), maximum))
    rounded = _round_half_up(float(value) * INTERVAL_MULTIPLIER)
    return max(minimum, min(maximum, rounded))


def _scheduled_days(interval_days: float) -> int:
    return max(1, _round_half_up(float(interval_days or 0.0)))


def _good_interval_days(interval_days: float, ease: float, due_at: int | None, now_ms: int) -> float:
    """Review «Хорошо» interval, following Anki's SM-2 review formulas.

    ``days_late`` is derived from the stored due timestamp like Anki derives it
    from calendar-day rollovers: the whole days between due time and ``now``.
    """
    scheduled = _scheduled_days(interval_days)
    due = int(due_at or 0) if due_at is not None else 0
    days_late = (int(now_ms) - due) // DAY_MS if due > 0 else 0
    ease = max(MIN_EASE, float(ease or DEFAULT_EASE))

    if days_late < 0:
        elapsed = max(0, scheduled + days_late)
        raw = max(float(elapsed) * ease, float(scheduled))
        return float(_constrain_days(raw, 1))

    days_late = max(0, days_late)
    current = float(scheduled)
    hard_days = _constrain_days(current * HARD_MULTIPLIER, scheduled + 1)
    good_minimum = hard_days + 1 if HARD_MULTIPLIER > 1.0 else scheduled + 1
    raw = (current + days_late / 2.0) * ease
    return float(_constrain_days(raw, good_minimum))


def _reserved_lapse_interval(interval_days: float) -> float:
    """Interval reserved for the review state after a lapse (Anki New interval)."""
    scheduled = _scheduled_days(interval_days)
    value = _round_half_up(scheduled * LAPSE_MULTIPLIER)
    value = max(MIN_LAPSE_INTERVAL_DAYS, min(MAX_INTERVAL_DAYS, value))
    return float(value)


def _normalize_state(progress: dict) -> tuple[str, int]:
    state = progress.get("state") or STATE_NEW
    if state not in STATES:
        state = STATE_NEW
    try:
        remaining = int(progress.get("remaining_steps") or 0)
    except (TypeError, ValueError):
        remaining = 0
    if state == STATE_LEARNING:
        # Legacy learning rows (before remaining_steps existed) were on the
        # old single 10-minute step, i.e. the last step of the new schedule.
        remaining = 1 if remaining < 1 else min(remaining, len(LEARN_STEPS_MS))
    elif state == STATE_RELEARNING:
        remaining = 1 if remaining < 1 else min(remaining, len(RELEARN_STEPS_MS))
    else:
        remaining = 0
    return state, remaining


def apply_review(progress: dict, rating: str, now_ms: int) -> dict:
    """Return a new progress dict after grading a card."""
    if rating not in RATINGS:
        raise ValueError(f"Unknown rating: {rating!r}")

    state, remaining = _normalize_state(progress)
    interval = float(progress.get("interval_days") or 0.0)
    ease = float(progress.get("ease") or DEFAULT_EASE)
    reps = int(progress.get("reps") or 0)
    lapses = int(progress.get("lapses") or 0)
    now_ms = int(now_ms)

    if state in (STATE_NEW, STATE_LEARNING):
        if rating == AGAIN:
            # Again always restarts the learning steps at the first step.
            new_state = STATE_LEARNING
            remaining = len(LEARN_STEPS_MS)
            interval = 0.0
            due_at = now_ms + LEARN_STEPS_MS[0]
        else:
            current_remaining = len(LEARN_STEPS_MS) if state == STATE_NEW else remaining
            index = len(LEARN_STEPS_MS) - current_remaining
            next_index = index + 1
            if next_index < len(LEARN_STEPS_MS):
                new_state = STATE_LEARNING
                remaining = current_remaining - 1
                interval = 0.0
                due_at = now_ms + LEARN_STEPS_MS[next_index]
            else:
                # Good on the last learning step graduates the card.
                new_state = STATE_REVIEW
                remaining = 0
                interval = float(GRADUATING_INTERVAL_DAYS)
                due_at = now_ms + int(round(interval * DAY_MS))
    elif state == STATE_REVIEW:
        if rating == AGAIN:
            lapses += 1
            ease = max(MIN_EASE, round(ease - EASE_AGAIN_PENALTY, 3))
            interval = _reserved_lapse_interval(interval)
            new_state = STATE_RELEARNING
            remaining = len(RELEARN_STEPS_MS)
            due_at = now_ms + RELEARN_STEPS_MS[0]
        else:
            interval = _good_interval_days(interval, ease, progress.get("due_at"), now_ms)
            new_state = STATE_REVIEW
            remaining = 0
            due_at = now_ms + int(round(interval * DAY_MS))
    else:  # STATE_RELEARNING
        if rating == AGAIN:
            interval = _reserved_lapse_interval(interval)
            new_state = STATE_RELEARNING
            remaining = len(RELEARN_STEPS_MS)
            due_at = now_ms + RELEARN_STEPS_MS[0]
        else:
            index = len(RELEARN_STEPS_MS) - remaining
            next_index = index + 1
            if next_index < len(RELEARN_STEPS_MS):
                new_state = STATE_RELEARNING
                remaining = remaining - 1
                due_at = now_ms + RELEARN_STEPS_MS[next_index]
            else:
                # Good on the last relearning step returns to review with the
                # interval reserved when the card lapsed.
                interval = float(_constrain_days(interval, MIN_LAPSE_INTERVAL_DAYS))
                new_state = STATE_REVIEW
                remaining = 0
                due_at = now_ms + int(round(interval * DAY_MS))

    reps += 1
    return {
        "state": new_state,
        "due_at": due_at,
        "interval_days": interval,
        "ease": ease,
        "reps": reps,
        "lapses": lapses,
        "remaining_steps": remaining,
        "last_review_at": now_ms,
        "last_rating": rating,
    }


def _preview_label(outcome: dict, now_ms: int) -> str:
    if outcome["state"] in (STATE_LEARNING, STATE_RELEARNING):
        delay_ms = max(MINUTE_MS, int(outcome["due_at"]) - int(now_ms))
        return format_minutes(delay_ms / MINUTE_MS)
    return format_interval(outcome["interval_days"])


def preview(progress: dict, now_ms: int) -> dict:
    """Preview both rating outcomes without modifying anything."""
    now_ms = int(now_ms)
    result: dict[str, dict] = {}
    for rating in RATINGS:
        outcome = apply_review(progress, rating, now_ms)
        result[rating] = {
            "state": outcome["state"],
            "remaining_steps": outcome["remaining_steps"],
            "interval_days": outcome["interval_days"],
            "due_at": outcome["due_at"],
            "label": _preview_label(outcome, now_ms),
        }
    return result
