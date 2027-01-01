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

    def __post_init__(self):
        natural(self.orders)
        if not 0 < self.normal < self.elevated < 1 or not 0 < self.threshold < float("inf"):
            raise ValueError("Invalid monitoring configuration")
        if not isfinite(self.evidence) or self.evidence < 0:
            raise ValueError("Invalid monitoring state")

    @property
    def paused(self) -> bool:
        return self.evidence >= self.threshold

    def screen(self, channel: Channel) -> Channel:
        return replace(channel, free_window=False) if self.paused else channel

    def update(self, result: Result) -> Monitor:
        """Call once at the end of an order. Ignore correlated follow-ups and unasked cases."""
        if result.request:
            raise ValueError("Incomplete inquiry")
        if not result.records:
            return self
        if self.paused:
            raise ValueError("Review required before resuming the channel")
        yes = result.records[0].observation.answer == "left"
        ratio = self.elevated / self.normal if yes else (1 - self.elevated) / (1 - self.normal)
        return replace(self, evidence=max(0.0, self.evidence + log(ratio)), orders=self.orders + 1)
