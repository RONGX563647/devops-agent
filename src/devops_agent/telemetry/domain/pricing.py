from __future__ import annotations

from dataclasses import dataclass

from devops_agent.config import read_yaml

PRICES_FILE = "model_prices.yaml"

DEFAULT_UNIT_TOKENS = 1_000_000
DEFAULT_CURRENCY = "CNY"


@dataclass(frozen=True, slots=True)
class PriceRule:
    input: float
    output: float


@dataclass(frozen=True, slots=True)
class PriceTable:
    currency: str
    unit_tokens: int
    rules: dict[str, PriceRule]

    def price_of(self, model: str) -> PriceRule | None:
        rule = self.rules.get(model)
        if rule is not None:
            return rule
        lowered = model.strip().lower()
        for name, candidate in self.rules.items():
            if name.strip().lower() == lowered:
                return candidate
        return self.rules.get("*")

    def cost_of(self, model: str, input_tokens: int, output_tokens: int) -> float | None:
        rule = self.price_of(model)
        if rule is None:
            return None
        unit = self.unit_tokens or DEFAULT_UNIT_TOKENS
        return round(
            (max(0, input_tokens) * rule.input + max(0, output_tokens) * rule.output) / unit,
            6,
        )


def _rule_of(raw: object) -> PriceRule | None:
    if not isinstance(raw, dict):
        return None
    try:
        return PriceRule(
            input=float(raw.get("input", 0) or 0),
            output=float(raw.get("output", 0) or 0),
        )
    except (TypeError, ValueError):
        return None


def load_prices() -> PriceTable:
    raw = read_yaml(PRICES_FILE)
    models = raw.get("models")
    rules: dict[str, PriceRule] = {}
    if isinstance(models, dict):
        for name, item in models.items():
            rule = _rule_of(item)
            if rule is not None:
                rules[str(name)] = rule

    fallback = _rule_of(raw.get("default"))
    if fallback is not None:
        rules["*"] = fallback
    unit = raw.get("unit_tokens", DEFAULT_UNIT_TOKENS)
    return PriceTable(
        currency=str(raw.get("currency", DEFAULT_CURRENCY)),
        unit_tokens=int(unit) if isinstance(unit, int) and unit > 0 else DEFAULT_UNIT_TOKENS,
        rules=rules,
    )
