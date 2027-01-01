"""Optional one-sided Bernoulli CUSUM. One state per stable RFQ channel."""

from __future__ import annotations

from dataclasses import dataclass, replace
from math import isfinite, log

from src.engine.inquiry import Channel, Result
from src.engine.packages import natural


@dataclass(frozen=True)
class Monitor:
    normal: float
    elevated: float
    threshold: float
    evidence: float = 0
    orders: int = 0
    check_rates: tuple[float, float] | None = None
    check_evidence: float = 0

    def __post_init__(self):
        natural(self.orders)
        if not 0 < self.normal < self.elevated < 1 or not 0 < self.threshold < float("inf"):
            raise ValueError("Invalid monitoring configuration")
        if self.check_rates is not None:
            if len(self.check_rates) != 2 or not 0 < self.check_rates[0] < self.check_rates[1] < 1:
                raise ValueError("Invalid reversal rates")
        if any(not isfinite(v) or v < 0 for v in (self.evidence, self.check_evidence)):
            raise ValueError("Invalid monitoring state")

    @property
    def paused(self) -> bool:
        return self.evidence >= self.threshold or self.check_evidence >= self.threshold

    def screen(self, channel: Channel) -> Channel:
        return replace(channel, free_window=False) if self.paused else channel

    def update(self, result: Result) -> Monitor:
        """Call once at the end of an order. Use at most one event per chart per order."""
        if result.request:
            raise ValueError("Incomplete inquiry")
        if not result.records:
            return self
        if self.paused:
            raise ValueError("Review required before resuming the channel")
        yes = result.records[0].observation.answer == "left"
        ratio = self.elevated / self.normal if yes else (1 - self.elevated) / (1 - self.normal)
        score = self.check_evidence
        if self.check_rates:
            normal, elevated = self.check_rates
            for first, second in zip(result.records, result.records[1:], strict=False):
                if first.seller != second.seller or second.observation.answer == "silent":
                    continue
                reversed_choice = second.observation.answer == "right"
                likelihood = elevated / normal if reversed_choice else (1 - elevated) / (1 - normal)
                score = max(0.0, score + log(likelihood))
                break
        return replace(
            self, evidence=max(0.0, self.evidence + log(ratio)), orders=self.orders + 1, check_evidence=score
        )
