"""SQLite-backed Bayesian context scorer for PAPER-only M5 threshold adaptation."""
from __future__ import annotations

import math


class AdaptiveScorer:
    """Reads Bayesian outcomes from SQLite and returns bounded M5-only thresholds."""

    MIN_VOLUME_THRESHOLD = 1.35
    MAX_VOLUME_THRESHOLD = 2.25
    BASE_VOLUME_THRESHOLD = 1.50

    def __init__(self, ledger):
        self.ledger = ledger

    @staticmethod
    def context(*, volume_ratio: float, atr_fraction: float,
                divergence_fraction: float, utc_hour: int) -> dict:
        values = (volume_ratio, atr_fraction, divergence_fraction)
        if not all(math.isfinite(float(v)) and float(v) >= 0 for v in values):
            raise ValueError("Learning context values must be finite and nonnegative")
        if isinstance(utc_hour, bool) or not 0 <= int(utc_hour) <= 23:
            raise ValueError("UTC hour must be between 0 and 23")
        return {
            "volume_ratio": float(volume_ratio),
            "atr_fraction": float(atr_fraction),
            "feed_divergence_fraction": float(divergence_fraction),
            "utc_hour": int(utc_hour),
            "volume_bucket": "surge" if volume_ratio >= 2.0 else ("normal" if volume_ratio >= 1.0 else "quiet"),
            "atr_regime": "high" if atr_fraction >= 0.02 else ("normal" if atr_fraction >= 0.005 else "low"),
            "divergence_bucket": "wide" if divergence_fraction >= 0.02 else ("moderate" if divergence_fraction >= 0.005 else "tight"),
            "utc_hour_bucket": f"{int(utc_hour)//6:02d}",
        }

    def record_proposal(self, proposal_id: str, listing: str, context: dict) -> None:
        self.ledger.log_learning_proposal(proposal_id, listing, context)

    def thresholds(self, context: dict | None = None) -> dict:
        state = self.ledger.get_learning_state()
        posterior = state["win_probability"]
        context_posteriors = []
        if context is not None:
            for feature in ("volume_bucket","atr_regime","divergence_bucket","utc_hour_bucket"):
                bucket = str(context.get(feature,"unknown"))
                item = state["weights"].get(feature,{}).get(bucket)
                if item:
                    context_posteriors.append(float(item["alpha"]) / (float(item["alpha"]) + float(item["beta"])))
        contextual = sum(context_posteriors) / len(context_posteriors) if context_posteriors else posterior
        blended = 0.5 * posterior + 0.5 * contextual
        # Conservative shrinkage around the base threshold; clamp cannot disable M5 filters.
        threshold = self.BASE_VOLUME_THRESHOLD + (0.55 - blended) * 1.2
        threshold = min(self.MAX_VOLUME_THRESHOLD, max(self.MIN_VOLUME_THRESHOLD, threshold))
        return {
            "volume_surge_threshold": round(threshold, 4),
            "posterior_win_probability": round(posterior, 6),
            "contextual_win_probability": round(blended, 6),
            "alpha": state["alpha"],
            "beta": state["beta"],
            "wins": state["wins"],
            "losses": state["losses"],
            "weights": state["weights"],
        }
