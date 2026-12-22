import pytest

from app.models import ArticleData, TemperatureContributionData
from app.profile_config import (
    choose_basket_articles,
    compute_max_outlier_lines,
    postal_code_matches_patterns,
)
from app.schemas import SimulationStartRequest


def _valid_start_payload(**overrides):
    data = {
        "area_profile_id": 1,
        "target_orders": 5,
        "existing_customer_ratio": 0.5,
        "concurrency": 2,
        "mode": "fast",
    }
    data.update(overrides)
    return data


def test_simulation_start_request_accepts_collision_fields() -> None:
    req = SimulationStartRequest(
        **_valid_start_payload(
            collision_policy="single_winner",
            idempotency_key="req-001_abc:def",
            lock_timeout_seconds=15.0,
        )
    )
    assert req.collision_policy == "single_winner"
    assert req.idempotency_key == "req-001_abc:def"
    assert req.lock_timeout_seconds == 15.0


@pytest.mark.parametrize(
    "overrides",
    [
        {"idempotency_key": "bad key with spaces"},
        {"idempotency_key": "a" * 129},
        {"collision_policy": "invalid"},
        {"lock_timeout_seconds": 0.1},
        {"article_categories": []},
        {
            "temperature_contribution": [
                {"temperature_class": "AMBIENT", "contribution_factor": 60},
                {"temperature_class": "CHILLED", "contribution_factor": 50},
            ]
        },
        {
            "temperature_contribution": [
                {"temperature_class": "AMBIENT", "contribution_factor": 30},
                {"temperature_class": "AMBIENT", "contribution_factor": 20},
            ]
        },
    ],
)
def test_simulation_start_request_rejects_invalid_inputs(overrides: dict) -> None:
    with pytest.raises(ValueError):
        SimulationStartRequest(**_valid_start_payload(**overrides))


def test_profile_config_helpers() -> None:
    assert compute_max_outlier_lines(10, 20.0) == 12
    assert postal_code_matches_patterns("1010", ["10##"]) is True
    assert postal_code_matches_patterns("2010", ["10##"]) is False

    articles = [
        ArticleData(id=1, sku="A1", name="Pasta", category="Dry", price=1.5, uom="EA", pack_unit_no="1", active=True, temperature_class="AMBIENT"),
        ArticleData(id=2, sku="C1", name="Milk", category="Dairy", price=1.2, uom="EA", pack_unit_no="1", active=True, temperature_class="CHILLED"),
    ]
    basket = choose_basket_articles(
        articles,
        4,
        [TemperatureContributionData(temperature_class="CHILLED", contribution_factor=50)],
    )
    assert len(basket) == 4
