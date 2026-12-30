"""Conservative recovery of additional Riot backoff, separate from known quotas."""
from dataclasses import dataclass

KNOWN_SUCCESSES = 60
KNOWN_QUIET_SECONDS = 1800
UNCERTAIN_SUCCESSES = 120
UNCERTAIN_QUIET_SECONDS = 3600
RECOVERY_FACTOR = 0.9
MAX_ADAPTIVE_SPACING = 10.0


@dataclass(frozen=True)
class Pace:
    spacing: float = 0.0
    advertised: float = 0.0
    clean_successes: int = 0
    last_pressure_at: float = 0.0
    last_recovery_at: float = 0.0


def next_pace(previous: Pace, *, now: float, floor: float, learned: float,
              clean: bool, pressure: bool, adaptive: bool, uncertain: bool,
              allow_unadvertised_recovery: bool = False) -> Pace:
    """Keep every confirmed quota floor; cautiously undo only extra backoff.

    A clean response means an unsaturated 2xx, not merely absence of a 429.
    Unknown/service limits require a longer clean streak and quiet period.
    If a method has never advertised a limit, recovery is allowed only with a
    confirmed application header and stops at twice the configured shared floor.
    The caller continues enforcing the shared minimum, daily cap and Retry-After.
    """
    advertised = max(previous.advertised, learned)
    spacing = max(previous.spacing, advertised)
    last_pressure = previous.last_pressure_at
    last_recovery = previous.last_recovery_at
    successes = previous.clean_successes
    if pressure:
        last_pressure = now
        successes = 0
        if adaptive:
            spacing = max(spacing, min(MAX_ADAPTIVE_SPACING,
                                       max(floor, previous.spacing) * 1.15))
    elif not clean:
        successes = 0
    else:
        successes = min(successes + 1, 100000)
        has_floor = advertised > 0
        # No relevant advertised quota is inherently uncertain; even an
        # observed application header is not a guarantee of upstream capacity.
        cautious = uncertain or not has_floor
        minimum = max(floor, advertised)
        if not has_floor:
            minimum = max(minimum, 2 * floor)
        enough = successes >= (UNCERTAIN_SUCCESSES if cautious else KNOWN_SUCCESSES)
        quiet = now - max(last_pressure, last_recovery) >= (
            UNCERTAIN_QUIET_SECONDS if cautious else KNOWN_QUIET_SECONDS)
        if (has_floor or allow_unadvertised_recovery) and enough and quiet and spacing > minimum:
            spacing = max(minimum, spacing * RECOVERY_FACTOR)
            successes = 0
            last_recovery = now
    return Pace(spacing, advertised, successes, last_pressure, last_recovery)
