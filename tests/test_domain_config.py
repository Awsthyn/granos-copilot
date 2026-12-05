import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.core import domain_config
from app.core.domain_config import (
    CONFIG_DIR,
    CONTRATOS_FILE,
    MERMAS_FILE,
    RANGOS_FILE,
    DomainConfigError,
    load_domain_config,
)
from app.main import create_app
from tests.conftest import make_settings

Mutation = Callable[[dict[str, Any]], None]


def _config_copy(tmp_path: Path, filename: str, mutate: Mutation) -> Path:
    """Copy config/ to tmp_path, editing one file's parsed YAML with `mutate`."""
    target = tmp_path / "config"
    shutil.copytree(CONFIG_DIR, target)
    data: dict[str, Any] = yaml.safe_load((target / filename).read_text(encoding="utf-8"))
    mutate(data)
    (target / filename).write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")  # pyright: ignore[reportUnknownMemberType]
    return target


def test_repository_config_files_are_valid() -> None:
    """Protects the shipped domain files; rejects a committed config that fails validation."""
    config = load_domain_config()

    assert set(config.mermas.grains) == {"soja", "maiz", "trigo"}
    assert set(config.contratos.contracts) == {"soja", "maiz", "trigo"}
    assert config.contratos.contracts["soja"].source.page == 1
    assert len(config.rangos.ranges) == 8


def _drop(*keys: str) -> Mutation:
    """Mutation that deletes the entry at `keys` (a path into the YAML document)."""

    def mutate(data: dict[str, Any]) -> None:
        target: Any = data
        for key in keys[:-1]:
            target = target[key]
        target.pop(keys[-1])

    return mutate


def _blank(*keys: str) -> Mutation:
    """Mutation that sets the entry at `keys` to an empty value of its type."""

    def mutate(data: dict[str, Any]) -> None:
        target: Any = data
        for key in keys[:-1]:
            target = target[key]
        target[keys[-1]] = type(target[keys[-1]])()

    return mutate


CITATION_CASES: list[tuple[str, tuple[str, ...], Mutation]] = [
    (MERMAS_FILE, ("grains", "soja", "source"), _drop("grains", "soja", "source")),
    (MERMAS_FILE, ("grains", "maiz", "version"), _drop("grains", "maiz", "version")),
    (
        MERMAS_FILE,
        ("grains", "trigo", "handling_shrink", "page"),
        _drop("grains", "trigo", "handling_shrink", "page"),
    ),
    (
        MERMAS_FILE,
        ("grains", "soja", "drying_shrink_table", "pages"),
        _blank("grains", "soja", "drying_shrink_table", "pages"),
    ),
    (CONTRATOS_FILE, ("contracts", "soja", "source"), _drop("contracts", "soja", "source")),
    (
        CONTRATOS_FILE,
        ("contracts", "maiz", "source", "version"),
        _drop("contracts", "maiz", "source", "version"),
    ),
    (
        CONTRATOS_FILE,
        ("contracts", "trigo", "source", "page"),
        _drop("contracts", "trigo", "source", "page"),
    ),
    (
        CONTRATOS_FILE,
        ("contracts", "trigo", "source", "version"),
        _blank("contracts", "trigo", "source", "version"),
    ),
]


@pytest.mark.parametrize(("filename", "location", "mutate"), CITATION_CASES)
def test_missing_citation_fails_with_clear_message(
    tmp_path: Path, filename: str, location: tuple[str, ...], mutate: Mutation
) -> None:
    """Protects 'no value without source'; rejects a file missing its source, version or page."""
    config_dir = _config_copy(tmp_path, filename, mutate)

    with pytest.raises(DomainConfigError) as excinfo:
        load_domain_config(config_dir)

    message = str(excinfo.value)
    assert filename in message
    assert ".".join(location) in message


def test_missing_file_fails_with_its_path(tmp_path: Path) -> None:
    """Protects startup diagnostics; rejects an opaque error when a config file is absent."""
    config_dir = tmp_path / "config"
    shutil.copytree(CONFIG_DIR, config_dir)
    (config_dir / CONTRATOS_FILE).unlink()

    with pytest.raises(DomainConfigError, match="missing domain config file"):
        load_domain_config(config_dir)


def _set_first_range_max(data: dict[str, Any]) -> None:
    data["ranges"][0]["max"] = 1


def _reverse_soja_rows(data: dict[str, Any]) -> None:
    data["grains"]["soja"]["drying_shrink_table"]["rows"].reverse()


def test_range_must_contain_observed_prices(tmp_path: Path) -> None:
    """Protects the documented range method; rejects a band narrower than the observed prices."""
    config_dir = _config_copy(tmp_path, RANGOS_FILE, _set_first_range_max)

    with pytest.raises(DomainConfigError, match=r"ranges\.0"):
        load_domain_config(config_dir)


def test_unsorted_shrink_table_is_rejected(tmp_path: Path) -> None:
    """Protects shrink lookups; rejects a moisture table with rows out of order."""
    config_dir = _config_copy(
        tmp_path,
        MERMAS_FILE,
        _reverse_soja_rows,
    )

    with pytest.raises(DomainConfigError, match="sorted by moisture"):
        load_domain_config(config_dir)


def test_app_refuses_to_start_with_invalid_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Protects startup; rejects an API that boots without a cited contracts file."""
    config_dir = _config_copy(tmp_path, CONTRATOS_FILE, _drop("contracts", "soja", "source"))
    monkeypatch.setattr(domain_config, "CONFIG_DIR", config_dir)
    domain_config.get_domain_config.cache_clear()

    with pytest.raises(DomainConfigError, match=r"contracts\.soja\.source"):
        create_app(make_settings())
