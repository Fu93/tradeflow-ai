"""Public response-time assumptions. A bid consumes a turn even if no time elapses."""

from dataclasses import dataclass, replace

from src.config.heuristics import V3_DEPTH
from src.engine.market import Market, Move
from src.engine.packages import natural


@dataclass(frozen=True)
class Window:
    seller: str
    expires_at: int  # exclusive, in seconds, in the same time base as Timing.now
    reply_seconds: int
    hold: str = "unknown"  # applies only to this exact offer after a plain refusal

    def __post_init__(self):
        natural(self.expires_at, self.reply_seconds)
        if self.hold not in ("confirmed", "released", "unknown"):
            raise ValueError("Invalid price hold")


@dataclass(frozen=True)
class Timing:
    now: int
    windows: tuple[Window, ...]

    def __post_init__(self):
        natural(self.now)
        if len({w.seller for w in self.windows}) != len(self.windows) or any(
            w.expires_at <= self.now for w in self.windows
        ):
            raise ValueError("Duplicate or expired quote window")

    def get(self, seller: str) -> Window:
        return next(w for w in self.windows if w.seller == seller)

    def valid_until(self, clock: int) -> int:
        """First second any purchase option could change in the two-step tree."""
        waits = {w.reply_seconds for w in self.windows}
        offsets = {0}
        for _ in range(min(2, V3_DEPTH - clock)):
            offsets.update({t + delta for t in offsets for delta in waits})
        return min(w.expires_at - t for w in self.windows for t in offsets if w.expires_at - t > self.now)

    def advance(self, board: Market, move: Move, reply: int | None, declined: bool):
        """A counter replaces its quote. An exit always removes it. Check rivals independently."""
        active = board.check(move)
        if active is None or not move.bid or (declined and reply is not None):
            raise ValueError("Expected an unresolved bid")
        now = self.now + self.get(active.seller).reply_seconds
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
                elif not declined or w.hold != "confirmed":
                    continue
            live.append(replace(q, through=V3_DEPTH))
            windows.append(w)
        return replace(board, clock=board.clock + 1, quotes=tuple(live)), Timing(now, tuple(windows))
