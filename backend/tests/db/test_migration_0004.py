"""0004: asset profile and settings on projects; any code allowed. Existing rows are filled."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from .conftest import downgrade, reset_schema, upgrade

_INSERT = "INSERT INTO projects (code, name, language, config_key) VALUES (:c, 'p', 'en', 'vl')"


@pytest.fixture
def at_0003(engine: Engine) -> Iterator[Engine]:
    reset_schema(engine)
    upgrade(engine, "0003")
    try:
        yield engine
    finally:
        reset_schema(engine)
        upgrade(engine)


def test_upgrade_fills_known_assets_and_defaults_the_rest(at_0003: Engine) -> None:
    with at_0003.begin() as conn:
        for code in ("VL", "AT"):
            conn.execute(text(_INSERT), {"c": code})
    upgrade(at_0003)
    with at_0003.connect() as conn:
        rows = {
            r.code: r
            for r in conn.execute(
                text(
                    "SELECT code, asset_type, capacity_value, capacity_unit, strategy, country, "
                    "timezone, owner, check_cycle, archived FROM projects"
                )
            )
        }
    vl, at = rows["VL"], rows["AT"]
    assert (vl.asset_type, vl.strategy, vl.country, vl.timezone) == (
        "subsea_interconnector", "grid_infra", "GB", "Europe/London",
    )  # fmt: skip
    assert (vl.capacity_value, vl.capacity_unit) == (1400, "MW")
    assert (at.asset_type, at.strategy, at.country, at.timezone) == (
        "solar", "renewables", "MX", "America/Mexico_City",
    )  # fmt: skip
    assert (at.capacity_value, at.capacity_unit) == (180, "MW")
    assert vl.owner is None  # not in any repository document
    assert (vl.check_cycle, vl.archived) == ("quarterly", False)


def test_any_code_is_allowed_but_profile_values_are_checked(at_0003: Engine) -> None:
    with pytest.raises(IntegrityError, match="ck_projects_code_valid"), at_0003.begin() as conn:
        conn.execute(text(_INSERT), {"c": "ZZ"})
    upgrade(at_0003)
    with at_0003.begin() as conn:
        conn.execute(text(_INSERT), {"c": "ZZ"})
    for sql, check in (
        ("UPDATE projects SET asset_type = 'wind'", "ck_projects_asset_type_valid"),
        ("UPDATE projects SET strategy = 'x'", "ck_projects_strategy_valid"),
        ("UPDATE projects SET country = 'FR'", "ck_projects_country_valid"),
        ("UPDATE projects SET check_cycle = 'monthly'", "ck_projects_check_cycle_valid"),
        ("UPDATE projects SET capacity_value = 1", "ck_projects_capacity_both_or_none"),
    ):
        with pytest.raises(IntegrityError, match=check), at_0003.begin() as conn:
            conn.execute(text(sql))


def test_code_stays_unique(at_0003: Engine) -> None:
    upgrade(at_0003)
    with at_0003.begin() as conn:
        conn.execute(text(_INSERT), {"c": "ZZ"})
    with pytest.raises(IntegrityError, match="uq_projects_code"), at_0003.begin() as conn:
        conn.execute(text(_INSERT), {"c": "ZZ"})


def test_downgrade_drops_columns_and_restores_the_code_check(at_0003: Engine) -> None:
    upgrade(at_0003)
    downgrade(at_0003, "0003")
    columns = {c["name"] for c in inspect(at_0003).get_columns("projects")}
    assert not columns & {"asset_type", "capacity_value", "archived", "check_cycle", "updated_at"}
    with pytest.raises(IntegrityError, match="ck_projects_code_valid"), at_0003.begin() as conn:
        conn.execute(text(_INSERT), {"c": "ZZ"})
    upgrade(at_0003)
