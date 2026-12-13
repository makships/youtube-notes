"""Tests for scripts/cost.py — Fuel iX call cost computation + projection + cap."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.cost import (
    CostCapExceeded,
    check_cap,
    compute_cost,
    project_cost,
)

HAIKU = "claude-haiku-4-5-20251001"
SONNET = "claude-sonnet-4-6"
HAIKU_55 = "claude-haiku-5-5"
SONNET_55 = "claude-sonnet-5-5"


class TestModelPricingData:
    def test_haiku_55_rates(self):
        usage = {"prompt_tokens": 10_000, "completion_tokens": 2_000}
        # 10K * $0.10 + 2K * $0.50 = $0.001 + $0.001
        assert compute_cost(usage, HAIKU_55) == pytest.approx(0.002, abs=1e-6)

    def test_sonnet_55_rates(self):
        usage = {"prompt_tokens": 10_000, "completion_tokens": 2_000}
        # 10K * $2 + 2K * $10 = $0.02 + $0.02
        assert compute_cost(usage, SONNET_55) == pytest.approx(0.04, abs=1e-6)

    def test_long_context_rates_above_threshold(self):
        usage = {"prompt_tokens": 100_001, "completion_tokens": 1_000}
        # 100,001 * $0.50 + 1K * $2.50 = $0.0500005 + $0.0025
        assert compute_cost(usage, HAIKU_55) == pytest.approx(0.0525005, abs=1e-5)

    def test_base_rates_at_threshold(self):
        usage = {"prompt_tokens": 100_000, "completion_tokens": 0}
        assert compute_cost(usage, HAIKU_55) == pytest.approx(0.01, abs=1e-6)

    def test_project_cost_uses_long_context_when_estimate_exceeds_threshold(self):
        # 400K chars / 3.5 * 1.2 = ~137K tokens > 100K
        cost = project_cost(prompt_chars=400_000, model=HAIKU_55, max_output_tokens=1_000)
        tokens = 400_000 / 3.5 * 1.2
        assert cost == pytest.approx((tokens * 0.50 + 1_000 * 2.50) / 1e6, abs=1e-6)

    def test_project_cost_base_rates_below_threshold(self):
        cost = project_cost(prompt_chars=3_500, model=HAIKU_55, max_output_tokens=1_000)
        assert cost == pytest.approx((1_200 * 0.10 + 1_000 * 0.50) / 1e6, abs=1e-6)

    def test_unknown_model_uses_family_max_and_warns(self, caplog):
        usage = {"prompt_tokens": 10_000, "completion_tokens": 2_000}
        with caplog.at_level("WARNING"):
            cost = compute_cost(usage, "claude-haiku-9-9")
        # Most expensive haiku entry is claude-haiku-4-5 ($1 / $4)
        assert cost == pytest.approx(0.018, abs=1e-6)
        assert "claude-haiku-9-9" in caplog.text

    def test_unknown_model_without_family_uses_most_expensive(self, caplog):
        usage = {"prompt_tokens": 10_000, "completion_tokens": 2_000}
        with caplog.at_level("WARNING"):
            cost = compute_cost(usage, "mystery-model")
        assert cost == pytest.approx(0.06, abs=1e-6)  # sonnet 4.6 rates


class TestComputeCost:
    def test_haiku_no_cache(self):
        usage = {"prompt_tokens": 10_000, "completion_tokens": 2_000}
        # 10K * $1/MTok + 2K * $4/MTok = $0.01 + $0.008 = $0.018
        cost = compute_cost(usage, HAIKU)
        assert cost == pytest.approx(0.018, abs=1e-6)

    def test_sonnet_no_cache(self):
        usage = {"prompt_tokens": 10_000, "completion_tokens": 2_000}
        # 10K * $3/MTok + 2K * $15/MTok = $0.03 + $0.03 = $0.06
        cost = compute_cost(usage, SONNET)
        assert cost == pytest.approx(0.06, abs=1e-6)

    def test_with_cache_read(self):
        # Cached tokens bill at 10% of normal input rate
        usage = {
            "prompt_tokens": 20_000,
            "completion_tokens": 1_000,
            "cache_read_input_tokens": 15_000,
        }
        # Cached: 15K * $0.10/MTok = $0.0015
        # Uncached input: 5K * $1/MTok = $0.005
        # Output: 1K * $4/MTok = $0.004
        # Total: $0.0105
        cost = compute_cost(usage, HAIKU)
        assert cost == pytest.approx(0.0105, abs=1e-6)

    def test_with_cache_creation(self):
        # cache_creation_input_tokens shows the prompt portion that was cached for future use.
        # Anthropic bills cache_creation at 1.25× normal input rate.
        usage = {
            "prompt_tokens": 20_000,
            "completion_tokens": 1_000,
            "cache_creation_input_tokens": 15_000,
        }
        # Cache creation: 15K * $1.25/MTok = $0.01875
        # Uncached input: 5K * $1/MTok = $0.005
        # Output: 1K * $4/MTok = $0.004
        # Total: $0.02775
        cost = compute_cost(usage, HAIKU)
        assert cost == pytest.approx(0.02775, abs=1e-6)

    def test_zero_usage(self):
        assert compute_cost({"prompt_tokens": 0, "completion_tokens": 0}, HAIKU) == 0.0

    def test_both_cache_read_and_creation_in_same_call(self):
        # Edge case: both cache_read and cache_creation present (e.g., multi-recipe run
        # where an earlier recipe created the cache and a later recipe both read and
        # extended it). Both should be subtracted from prompt to compute uncached.
        usage = {
            "prompt_tokens": 20_000,
            "completion_tokens": 500,
            "cache_read_input_tokens": 10_000,
            "cache_creation_input_tokens": 5_000,
        }
        # Uncached: 20K - 10K - 5K = 5K * $1/MTok = $0.005
        # Cache read: 10K * $0.10/MTok = $0.001
        # Cache create: 5K * $1.25/MTok = $0.00625
        # Output: 500 * $4/MTok = $0.002
        # Total: $0.01425
        cost = compute_cost(usage, HAIKU)
        assert cost == pytest.approx(0.01425, abs=1e-6)


class TestProjectCost:
    def test_haiku_basic(self):
        # 14K chars ≈ 4K tokens prompt + 4K output max = ~ $0.020
        cost = project_cost(prompt_chars=14_000, model=HAIKU, max_output_tokens=4_000)
        # 4000 tokens * 1.2 safety = 4800 input * $1/MTok = $0.0048
        # 4000 output * $4/MTok = $0.016
        # Total ~ $0.0208
        assert 0.015 < cost < 0.030

    def test_sonnet_higher(self):
        haiku = project_cost(prompt_chars=14_000, model=HAIKU, max_output_tokens=4_000)
        sonnet = project_cost(prompt_chars=14_000, model=SONNET, max_output_tokens=4_000)
        assert sonnet > haiku * 3  # Sonnet is ~3-4x Haiku across the board

    def test_grows_with_input(self):
        small = project_cost(prompt_chars=10_000, model=HAIKU, max_output_tokens=2_000)
        large = project_cost(prompt_chars=100_000, model=HAIKU, max_output_tokens=2_000)
        assert large > small

    def test_grows_with_max_output(self):
        small = project_cost(prompt_chars=10_000, model=HAIKU, max_output_tokens=500)
        large = project_cost(prompt_chars=10_000, model=HAIKU, max_output_tokens=8_000)
        assert large > small

    def test_unknown_model_does_not_raise(self):
        assert project_cost(prompt_chars=1000, model="bogus", max_output_tokens=100) > 0


class TestCheckCap:
    def test_under_cap_passes(self):
        # Should not raise
        check_cap(projected=0.05, cap=0.50, label="test-video")

    def test_at_cap_passes(self):
        check_cap(projected=0.50, cap=0.50, label="test")

    def test_over_cap_raises(self):
        with pytest.raises(CostCapExceeded) as exc:
            check_cap(projected=0.60, cap=0.50, label="test-video")
        assert "0.60" in str(exc.value)
        assert "0.50" in str(exc.value)
        assert "test-video" in str(exc.value)

    def test_none_cap_passes(self):
        check_cap(projected=999.99, cap=None, label="no-cap")
