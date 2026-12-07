"""VAT / CT strip unit tests (no network)."""

from __future__ import annotations

from oil_data_ingest.sunsirs.normalize import consumption_tax_rmb_mt, net_realised_rmb_mt

_CFG = {
    "vat_rate": 0.13,
    "consumption_tax": {
        "gasoline": {"cny_per_liter": 1.52, "liters_per_tonne": 1388},
        "naphtha": {"cny_per_liter": 1.52, "liters_per_tonne": 1385},
    },
}


def test_gasoline_strips_vat_and_ct():
    # 1130 gross → 1000 ex-VAT → minus 1.52*1388 CT
    net = net_realised_rmb_mt(
        1130.0, product="gasoline", tax_basis="vat+ct", config=_CFG
    )
    assert abs(net - (1000.0 - 1.52 * 1388)) < 1e-6


def test_px_strips_vat_only():
    net = net_realised_rmb_mt(1130.0, product="px", tax_basis="vat", config=_CFG)
    assert abs(net - 1000.0) < 1e-6


def test_ct_rmb_mt():
    assert consumption_tax_rmb_mt("naphtha", _CFG) == 1.52 * 1385
    assert consumption_tax_rmb_mt("px", _CFG) == 0.0
