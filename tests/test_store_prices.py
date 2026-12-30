import json
from unittest.mock import Mock

import pytest

from mccad import store_prices
from mccad.production import routes


def row(vendor, sku, count=1):
    return {
        "id": "part:one",
        "vendor": vendor,
        "sku": sku,
        "method": "buy",
        "quantity": count,
        "product_url": "https://example.org/ignore-me",
    }


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    folder = tmp_path / "desktop"
    (folder / "supplier-links").mkdir(parents=True)
    return folder


def test_customer_sources_are_local_and_fail_closed(desktop, monkeypatch):
    read = Mock(side_effect=AssertionError)
    monkeypatch.setattr(store_prices, "_read", read)
    never = Mock(side_effect=AssertionError)
    for prefs in ['{"enabled":[]}', "bad JSON"]:
        (desktop / "supplier-preferences.json").write_text(prefs)
        rows = [row("wcp", "WCP-1315"), row("adafruit", "1893"), row("rev", "REV-11-1850")]
        store_prices.refresh_rows(rows, "abc", never)
        assert all(x["lookup_status"] == "off" for x in rows)
    assert not read.called and not never.called


def test_manual_link_exact_match_and_quantity_tiers(desktop, monkeypatch):
    (desktop / "supplier-links/abc.json").write_text(
        json.dumps({"part:one": {"vendor": "adafruit", "sku": "1893"}})
    )
    fixture = {
        "product_id": "1893",
        "product_price": "9.95",
        "product_stock": "in stock",
        "discount_pricing": [
            {"min_qty": 10, "discounted_price": "8.96"},
            {"min_qty": 100, "discounted_price": "7.96"},
        ],
    }
    read = Mock(return_value=json.dumps(fixture))
    monkeypatch.setattr(store_prices, "_read", read)
    items = [row(None, None), row(None, None, 12)]
    store_prices.refresh_rows(items, "abc", None)
    read.assert_called_once_with("https://www.adafruit.com/api/products/1893")
    assert items[1]["unit_minor"] == 896
    assert [(x["volume"], x["batch"]) for x in routes(items[0], None, None)[0]["lots"]] == [
        (1, 995),
        (10, 8960),
        (100, 79600),
        (100_000, 79_600_000),
    ]
    other = row(None, None)
    store_prices.refresh_rows([other], "different-version", None)
    assert other["sku"] is None
    read.return_value = json.dumps({**fixture, "product_id": 1894})
    item = row("adafruit", "1893")
    item["unit_minor"] = 400
    store_prices.refresh_rows([item], "different-version", None)
    assert item["unit_minor"] == 400 and item["lookup_status"] == "unavailable"


def test_unavailable_stock_and_tampered_urls(desktop, monkeypatch):
    read = Mock(
        return_value=json.dumps({"product_id": "1893", "product_price": "3", "product_stock": "0"})
    )
    monkeypatch.setattr(store_prices, "_read", read)
    rows = [
        row("adafruit", "1893"),
        row("andymark", "../evil"),
        row("rev", "../../test"),
        row("gobilda", "666"),
    ]
    store_prices.refresh_rows(rows, "abc", None)
    assert rows[0]["available"] is False
    assert routes(rows[0], None, None)[0]["price"] is None
    read.assert_called_once_with("https://www.adafruit.com/api/products/1893")
    assert all(x["lookup_status"] == "unavailable" for x in rows[1:])


def test_sheet_variant_pack_mismatch_and_protected_quotes(desktop, monkeypatch):
    fixture = {
        "variants": [
            {"sku": "other", "price": 100, "id": 4},
            {"sku": "am-0980", "price": 3000, "available": True, "id": 6},
        ]
    }
    read = Mock(return_value=json.dumps(fixture))
    monkeypatch.setattr(store_prices, "_read", read)
    rows = [row("andymark", "am-0980") for _ in range(3)]
    rows[1]["units_per_pack"] = 2
    rows[2].update(basis="supplier_quote", unit_minor=2111)
    store_prices.refresh_rows(rows, "abc", None)
    assert read.call_count == 1 and read.call_args.args[0].startswith(
        "https://andymark.com/products/"
    )
    assert rows[0]["unit_minor"] == 3000 and rows[0]["product_url"].endswith("?variant=6")
    assert rows[1]["lookup_status"] == "unavailable"
    assert rows[2]["unit_minor"] == 2111 and rows[2]["lookup_status"] == "saved_quote"
