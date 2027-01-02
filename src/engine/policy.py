"""Strategy selection and one public ranking per buyer turn."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from types import MappingProxyType

from src.config.heuristics import DOWNSIDE_BPS
from src.engine.appetite import Appetite, AppetiteNegotiator
from src.engine.downside import DynamicMenus, DynamicNegotiator
from src.engine.acceptance_rates import AcceptanceMenus
from src.engine.calibration import CalibratedAgent, CalibratedMenus
from src.engine.closing import ClosingMenus
from src.engine.confidence import ConfidenceMenus
from src.engine.drift import Window
from src.engine.exchange import Decision, Negotiator, Position
from src.engine.joint import JointMenus
from src.engine.packages import Order
from src.engine.payoff import PayoffAgent, PayoffEvidence, PayoffMenus
from src.engine.reading import ReadingMenus
from src.engine.trust import TrustMenus

VERSION = "3.8-rc2"
DEFAULT_STRATEGY = "rc2"
History = Window | JointMenus
Menu = ClosingMenus | ReadingMenus | JointMenus


@dataclass(frozen=True)
class Policy:
    """A standalone forecast factory or the required type of bounded public history."""

    factory: Callable[[], Menu] | None = None
    history: type[Window] | type[JointMenus] | None = None

    def __post_init__(self):
        if (self.factory is None) == (self.history is None):
            raise ValueError("Specify exactly one forecast source")

    def restore(self, inputs: dict) -> History | None:
        if ("market_history" in inputs) != (self.history is not None):
            raise ValueError("Missing or unexpected market history")
        return self.history.restore(inputs["market_history"]) if self.history else None

    def model(self, market: History | None) -> Menu:
        if self.factory is not None and market is None:
            return self.factory()
        # Joint, trust and payoff inherit from one another but use different routing rules.
        if market is None or type(market) is not self.history:
            raise ValueError("Strategy requires matching session history")
        return market.model() if isinstance(market, Window) else market


POLICIES = MappingProxyType(
    {
        DEFAULT_STRATEGY: Policy(ClosingMenus),
        "ev": Policy(lambda: ReadingMenus(False)),
        "reader": Policy(lambda: ReadingMenus(True)),
        "adaptive": Policy(ConfidenceMenus),
        "stream": Policy(history=Window),
        JointMenus.strategy: Policy(history=JointMenus),
        AcceptanceMenus.strategy: Policy(history=AcceptanceMenus),
        DynamicMenus.strategy: Policy(history=DynamicMenus),
        TrustMenus.strategy: Policy(history=TrustMenus),
        PayoffMenus.strategy: Policy(history=PayoffMenus),
        CalibratedMenus.strategy: Policy(history=CalibratedMenus),
    }
)


def policy_for(strategy: str) -> Policy:
    if not isinstance(strategy, str) or strategy not in POLICIES:
        raise ValueError("Unknown decision strategy")
    return POLICIES[strategy]


def response_model(strategy: str, market: History | None = None) -> Menu:
    return policy_for(strategy).model(market)


@dataclass(frozen=True)
class RankedTurn:
    """The selected ranking, its forecast source and the evidence used at this position."""

    pos: Position
    order: Order
    strategy: str
    market: History | None
    menu: Menu
    exit_cost: float
    ranked: tuple[Decision, ...]
    expected: float
    exits: float
    payoff: PayoffEvidence | None
    appetite: Appetite | None = None


class TurnPlanner:
    """One planner per order. Model caches can be reused across confirmed responses."""

    def __init__(
        self,
        exit_cost: float,
        strategy: str = DEFAULT_STRATEGY,
        market: History | None = None,
        *,
        loss_weight_bps: int | None = None,
        appetite: dict | None = None,
    ):
        self.strategy = strategy
        if appetite is not None and (strategy != DynamicMenus.strategy or loss_weight_bps is not None):
            raise ValueError("Use appetite only with dynamic pricing and without a fixed loss weight")
        self.appetite = Appetite.parse(appetite) if appetite is not None else None
        # A one-off acceptance review starts at the published market prior.
        if strategy == AcceptanceMenus.strategy and market is None:
            market = AcceptanceMenus([])
        if strategy == DynamicMenus.strategy:
            if exit_cost != 0:
                raise ValueError("Dynamic pricing replaces the exit fee. Explicitly set exit_cost to zero.")
            if market is None:
                market = DynamicMenus([])
        elif loss_weight_bps is not None:
            raise ValueError("A downside preference requires dynamic pricing")
        self.market = market
        self.model = response_model(strategy, market)
        self.agent: Negotiator | PayoffAgent
        if isinstance(self.model, DynamicMenus) and self.appetite is not None:
            self.agent = AppetiteNegotiator(self.model, self.appetite)
        elif isinstance(self.model, DynamicMenus):
            self.agent = DynamicNegotiator(self.model, DOWNSIDE_BPS if loss_weight_bps is None else loss_weight_bps)
        elif isinstance(self.model, CalibratedMenus):
            self.agent = CalibratedAgent(self.model, exit_cost)
        elif isinstance(self.model, PayoffMenus):
            self.agent = PayoffAgent(self.model, exit_cost)
        else:
            self.agent = Negotiator(self.model, exit_cost)

    def evaluate(self, pos: Position, order: Order) -> RankedTurn:
        ranked = tuple(self.agent.rank(pos))
        best = ranked[0]
        menu = self.model
        payoff = None
        expected, exits = best.expected * order.quantity, best.exits
        if isinstance(self.agent, PayoffAgent):
            payoff = self.agent.evidence()
            expected, exits = self.agent.totals(best, order.quantity)
            if not payoff.last["take"]:
                # The visible forecast must match the safe ranking on a rejected read.
                if not isinstance(payoff.baseline.responses, ClosingMenus):
                    raise ValueError("Expected RC2 fallback")
                menu = payoff.baseline.responses
        return RankedTurn(
            pos,
            order,
            self.strategy,
            self.market,
            menu,
            self.agent.walk_cost,
            ranked,
            expected,
            exits,
            payoff,
            self.appetite,
        )
