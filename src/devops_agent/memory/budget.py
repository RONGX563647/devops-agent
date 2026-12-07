from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True, slots=True)
class Budget:
    window: int
    threshold: int
    fixed: int
    output_reserve: int
    history_max: int
    short_term: int
    episodic: int
    long_term: int
    headroom: int

    @property
    def history_limit(self) -> int:
        return self.short_term + self.headroom

    @property
    def note_limit(self) -> int:
        return self.episodic + self.long_term

    @property
    def overshoot(self) -> int:
        return (
            self.fixed + self.output_reserve + self.history_limit + self.note_limit
        ) - self.threshold

    @property
    def ok(self) -> bool:
        return self.overshoot <= max(4, int(self.threshold * 0.02))

    def as_dict(self) -> dict[str, int]:
        data = asdict(self)
        data.update(
            {
                "history_limit": self.history_limit,
                "note_limit": self.note_limit,
                "overshoot": self.overshoot,
            }
        )
        return data


def _share(total: int, ratio: float) -> int:
    return max(0, int(total * ratio))


def compute_budget(
    *,
    context_size: int,
    trigger_ratio: float,
    reserve_ratio: float,
    max_tokens: int | None,
    prefix_tokens: int,
    short_term_ratio: float,
    episodic_ratio: float,
    long_term_ratio: float,
    headroom_ratio: float,
    episodic_enabled: bool = True,
    long_term_enabled: bool = True,
    estimate_margin_ratio: float = 0.0,
) -> Budget:
    window = max(0, int(context_size))
    threshold = _share(window, trigger_ratio)
    output = max(0, int(max_tokens)) if max_tokens else _share(window, reserve_ratio)
    fixed = max(0, int(prefix_tokens * (1.0 + max(0.0, estimate_margin_ratio))))
    history_max = max(0, threshold - fixed - output)

    short = short_term_ratio
    episodic = episodic_ratio if episodic_enabled else 0.0
    long_term = long_term_ratio if long_term_enabled else 0.0

    short += 0.0 if episodic_enabled else episodic_ratio
    short += 0.0 if long_term_enabled else long_term_ratio

    return Budget(
        window=window,
        threshold=threshold,
        fixed=fixed,
        output_reserve=output,
        history_max=history_max,
        short_term=_share(history_max, short),
        episodic=_share(history_max, episodic),
        long_term=_share(history_max, long_term),
        headroom=_share(history_max, headroom_ratio),
    )
