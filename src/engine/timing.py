"""Public response-time assumptions. A bid consumes a turn even if no time elapses."""

from dataclasses import asdict, dataclass, replace
from math import isfinite

from src.config.heuristics import BASIS_POINTS_PER_UNIT, MINOR_PER_UNIT, V3_DEPTH
from src.engine.hazard_fit import incremental_hazard
from src.engine.market import Market, Move
from src.engine.packages import natural


@dataclass(frozen=True)
class RiskLimit:
    cap: float
    intercept: float
    gap: float

    def __post_init__(self):
        if not all(type(x) in (float, int) and isfinite(x) for x in (self.cap, self.intercept, self.gap)):
            raise ValueError("Invalid desk risk assumptions")
        if not 0 <= self.cap <= 1:
            raise ValueError("Invalid desk risk cap")

    def risk(self, ask, bid):
        return incremental_hazard(
            ask / MINOR_PER_UNIT, bid / MINOR_PER_UNIT, intercept=self.intercept, gap_coef=self.gap
        )


@dataclass(frozen=True)
class Window:
    seller: str
    expires_at: int
    reply_seconds: int
    hold: str = "unknown"
    late_seconds: int | None = None
    late_bps: int = 0
    refusal_bps: int = 0  # share of ordinary counter mass replaced by a plain refusal

    def __post_init__(self):
        natural(self.expires_at, self.reply_seconds, self.late_bps, self.refusal_bps)
        if self.hold not in ("confirmed", "released", "unknown"):
            raise ValueError("Invalid price hold")
        if self.late_seconds is not None:
            natural(self.late_seconds)
            if self.late_seconds <= self.reply_seconds or not 0 < self.late_bps < BASIS_POINTS_PER_UNIT:
                raise ValueError("Expected two distinct waits with positive weights")
        elif self.late_bps:
            raise ValueError("Missing late reply duration")
        if self.refusal_bps > BASIS_POINTS_PER_UNIT:
            raise ValueError("Invalid refusal assumption")

    def waits(self):
        if self.late_seconds is None:
            return ((self.reply_seconds, 1.0),)
        return (
            (self.reply_seconds, 1 - self.late_bps / BASIS_POINTS_PER_UNIT),
            (self.late_seconds, self.late_bps / BASIS_POINTS_PER_UNIT),
        )

    def public(self):
        data = asdict(self)
        if not self.late_bps:
            del data["late_seconds"], data["late_bps"]
        if not self.refusal_bps:
            del data["refusal_bps"]
        return data


@dataclass(frozen=True)
class Timing:
    now: int
    windows: tuple[Window, ...]
    risk: RiskLimit | None = None
    max_extra: int | None = None  # order cents, immediate fallback loss if the target exits

    def __post_init__(self):
        natural(self.now)
        if self.max_extra is not None:
            natural(self.max_extra)
        if len({w.seller for w in self.windows}) != len(self.windows) or any(
            w.expires_at <= self.now for w in self.windows
        ):
            raise ValueError("Duplicate or expired quote window")

    def get(self, seller: str) -> Window:
        return next(w for w in self.windows if w.seller == seller)

    def public(self):
        data = dict(now=self.now, windows=[w.public() for w in self.windows])
        if self.risk:
            data["risk"] = asdict(self.risk)
        if self.max_extra is not None:
            data["max_extra"] = self.max_extra
        return data

    def valid_until(self, clock: int) -> int | None:
        """First second any purchase option could change in the two-step tree."""
        if not self.windows:
            return None
        waits = {t for w in self.windows for t, _ in w.waits()}
        offsets = {0}
        for _ in range(min(2, V3_DEPTH - clock)):
            offsets.update({t + delta for t in offsets for delta in waits})
        return min(w.expires_at - t for w in self.windows for t in offsets if w.expires_at - t > self.now)

    def advance(self, board: Market, move: Move, reply: int | None, declined: bool, elapsed=None):
        """An actual elapsed duration supersedes the hypothetical waits used for ranking."""
        active = board.check(move)
        if active is None or not move.bid or (declined and reply is not None):
            raise ValueError("Expected an unresolved bid")
        window = self.get(active.seller)
        if elapsed is None:
            if window.late_bps:
                raise ValueError("Specify actual elapsed seconds")
            elapsed = window.reply_seconds
        natural(elapsed)
        now = self.now + elapsed
        counter = active.local.after(move.price, reply) if reply is not None else None
        live, windows = [], []
        for q in board.quotes:
            w = self.get(q.seller)
            if now >= w.expires_at:
                continue
            if q == active:
                if counter is not None:
                    q = replace(q, local=counter)
                    w = replace(w, hold="unknown")
                elif declined and w.hold == "confirmed":
                    q = replace(q, local=q.local.declined(move.price))
                else:
                    continue
            live.append(replace(q, through=V3_DEPTH))
            windows.append(w)
        return replace(board, clock=board.clock + 1, quotes=tuple(live)), replace(self, now=now, windows=tuple(windows))
