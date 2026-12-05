from collections import Counter
from decimal import Decimal

import pytest

from app.core.domain_config import load_rangos
from app.ingest.cuit import check_digit, fictitious_cuit, is_fictitious, is_valid
from app.ingest.demo import ANCHOR_DATE, DEFAULT_SEED, TONELADAS_POR_CAMION, generate


def test_check_digit_matches_hand_computed_example() -> None:
    """Protects the mod-11 algorithm; rejects a wrong digit for 99-12345678 (hand-computed: 1)."""
    # 9*5+9*4+1*3+2*2+3*7+4*6+5*5+6*4+7*3+8*2 = 219; 219 % 11 = 10; 11 - 10 = 1
    assert check_digit("9912345678") == 1
    assert fictitious_cuit(12345678) == "99-12345678-1"


@pytest.mark.parametrize("body", [10_000_000, 12_345_678, 55_555_555, 98_765_432, 99_999_999])
def test_fictitious_cuits_validate_and_tampering_breaks_them(body: int) -> None:
    """Protects CUIT validation; rejects accepting a CUIT whose check digit was altered."""
    cuit = fictitious_cuit(body)
    if cuit is None:  # remainder 10: no valid digit exists for this body
        assert check_digit(f"99{body:08d}") is None
        return
    assert is_valid(cuit)
    assert is_fictitious(cuit)
    tampered = cuit[:-1] + str((int(cuit[-1]) + 1) % 10)
    assert not is_valid(tampered)


@pytest.mark.parametrize("bad", ["99123456781", "99-1234567-1", "aa-12345678-1", ""])
def test_malformed_cuit_is_invalid(bad: str) -> None:
    """Protects the PP-NNNNNNNN-D format; rejects strings without dashes or with wrong lengths."""
    assert not is_valid(bad)


def test_demo_is_deterministic_for_a_seed() -> None:
    """Protects idempotent demo loads; rejects a generator whose output changes between runs."""
    assert generate(DEFAULT_SEED) == generate(DEFAULT_SEED)
    assert generate(DEFAULT_SEED).operaciones != generate(DEFAULT_SEED + 1).operaciones


def test_demo_producers_are_labeled_fictitious() -> None:
    """Protects the fictional-data rule; rejects a producer without 'Demo' or a non-99 CUIT."""
    productores = generate().productores

    assert len(productores) == 40
    assert all(" Demo " in p.razon_social for p in productores)
    assert all(is_fictitious(p.cuit) for p in productores)
    assert len({p.cuit for p in productores}) == 40
    assert len({p.razon_social for p in productores}) == 40


def test_demo_operations_satisfy_every_quality_rule() -> None:
    """Protects demo realism; rejects generated sales that `check` would flag as bad data."""
    dataset = generate()
    ranges = {(r.grano, r.moneda): r for r in load_rangos().ranges}
    operaciones = dataset.operaciones

    assert len(operaciones) == 400
    assert len({o.business_key for o in operaciones}) == 400
    for o in operaciones:
        assert o.toneladas > 0
        assert o.toneladas % TONELADAS_POR_CAMION == 0
        assert o.fecha_entrega_desde <= o.fecha_entrega_hasta
        assert o.fecha_operacion <= ANCHOR_DATE
        if o.tipo == "a_fijar":
            assert o.precio is None
        else:
            assert o.precio is not None
            band = ranges[(o.grano, o.moneda)]
            assert Decimal(str(band.min)) <= o.precio <= Decimal(str(band.max))
        if o.fecha_entrega_desde > ANCHOR_DATE:
            assert o.estado != "entregada"


def test_demo_mix_looks_like_an_inland_brokerage() -> None:
    """Protects scenario plausibility; rejects a demo with a missing grain or operation type."""
    operaciones = generate().operaciones
    granos = Counter(o.grano for o in operaciones)
    tipos = Counter(o.tipo for o in operaciones)

    assert set(granos) == {"soja", "maiz", "trigo", "girasol"}
    assert granos["soja"] > granos["girasol"]
    assert set(tipos) == {"venta_disponible", "venta_forward", "a_fijar"}
    assert all(
        o.fecha_entrega_desde > o.fecha_operacion for o in operaciones if o.tipo == "venta_forward"
    )
