"""Read exact listings from supported suppliers. Never follow project-provided URLs."""

import html
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

import httpx

from .api import outputs
from .live_vendor import MAX_RESPONSE

PUBLIC = frozenset({"wcp", "andymark", "adafruit", "rev", "gobilda"})
SUPPORTED = PUBLIC | {"mcmaster"}


def preferences():
    path = outputs() / "desktop" / "supplier-preferences.json"
    try:
        enabled = json.loads(path.read_bytes())["enabled"]
        if isinstance(enabled, list):
            return SUPPORTED.intersection(enabled)
    except FileNotFoundError:
        return PUBLIC
    except (OSError, TypeError, ValueError, KeyError):
        pass
    return frozenset()


def _read(url):
    with httpx.stream("GET", url, timeout=6, follow_redirects=False) as response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_bytes():
            data.extend(chunk)
            if len(data) > MAX_RESPONSE:
                raise ValueError("Supplier response too large")
    return data.decode("utf-8")


def _cents(amount):
    if not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?", str(amount)):
        raise ValueError("Expected a decimal price")
    value = Decimal(str(amount)) * 100
    if not 0 < value <= 1_000_000_000:
        raise ValueError("Unexpected amount")
    return int(value)


def _listing(url, price, stock, pack=1, breaks=None, currency="USD"):
    if (
        type(price) is not int
        or not 0 < price <= 1_000_000_000
        or type(stock) is not bool
        and stock is not None
    ):
        raise ValueError("Unconfirmed listing")
    tiers = {1: price}
    for minimum, cents in breaks or []:
        if (
            type(minimum) is not int
            or not 1 <= minimum <= 100000000
            or minimum in tiers
            and tiers[minimum] != cents
        ):
            raise ValueError("Invalid price tier")
        tiers[minimum] = cents
    return {
        "product_url": url,
        "unit_minor": price,
        "available": stock,
        "units_per_pack": pack,
        "currency": currency,
        "basis": "vendor_storefront",
        "observed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "price_breaks": [{"minimum": k, "unit_minor": v} for k, v in sorted(tiers.items())],
    }


def _fetch(vendor, sku, catalog):
    if vendor == "adafruit" and re.fullmatch("[1-9][0-9]{0,6}", sku):
        data = json.loads(_read("https://www.adafruit.com/api/products/" + sku))
        if str(data["product_id"]) == sku:
            discounts = data.get("discount_pricing") or []
            if isinstance(discounts, str):
                discounts = json.loads(discounts)
            stock = data.get("product_stock")
            available = str(stock).lower() == "in stock" or str(stock).isdigit() and int(stock) > 0
            return _listing(
                "https://www.adafruit.com/product/" + sku,
                _cents(data["product_price"]),
                available,
                breaks=[(row["min_qty"], _cents(row["discounted_price"])) for row in discounts],
            )
    if vendor == "rev" and re.fullmatch("REV-[0-9]{2}-[0-9]{3,6}", sku):
        url = "https://www.revrobotics.com/" + sku.lower() + "/"
        blocks = re.findall(
            r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>",
            _read(url),
            flags=re.IGNORECASE | re.DOTALL,
        )
        products = [json.loads(x) for x in blocks]
        (product,) = [
            x
            for x in products
            if isinstance(x, dict) and x.get("@type") == "Product" and x.get("sku") == sku
        ]
        offer = product["offers"]
        if offer["priceCurrency"] == "USD" and offer["@type"] == "Offer":
            return _listing(url, _cents(offer["price"]), offer["availability"].endswith("/InStock"))
    if vendor == "andymark" and (vendor, sku) in catalog:
        ref = catalog[vendor, sku]
        url = ref.product_url.split("?")[0]
        if re.fullmatch(r"https://andymark\.com/products/[a-z0-9-]+", url):
            variants = json.loads(_read(url + ".js"))["variants"]
            (product,) = [x for x in variants if (x.get("sku") or "").upper() == sku]
            if type(product["id"]) is int:
                return _listing(
                    url + "?variant=" + str(product["id"]),
                    product["price"],
                    product["available"],
                    ref.pack_qty,
                )
    if vendor == "gobilda" and (vendor, sku) in catalog:
        ref = catalog[vendor, sku]
        url = ref.product_url.split("?")[0]
        if re.fullmatch(r"https://www\.gobilda\.com/[a-z0-9-]+/", url):
            page = _read(url)
            head = page.split("</head>", 1)[0]
            first = page.split('data-product-sku="', 1)
            if (
                len(first) == 2
                and first[1].startswith(sku + '"')
                and 'property="product:price:currency" content="USD"' in head
                and re.search(
                    r"\b" + str(ref.pack_qty) + r"\s+Pack\b",
                    html.unescape(first[0][-2200:]),
                    re.IGNORECASE,
                )
            ):
                (price,) = re.findall(r'property="product:price:amount" content="([.0-9]+)"', head)
                return _listing(url, _cents(price), None, ref.pack_qty)
    if vendor == "mcmaster":
        from .mcmaster_catalog import offer_for

        data = offer_for(sku)
        offer = data["offer"]
        if offer and offer["pack_qty"] == 1 and offer["currency"]:
            tiers = [
                (t["minimum_quantity"], _cents(t["amount"]))
                for t in data["price_tiers"]
                if t["unit"].strip().lower() == "each"
            ]
            return _listing(
                data["product_url"],
                offer["pack_price_minor"],
                None,
                breaks=tiers,
                currency=offer["currency"],
            )
    raise ValueError("No verified match")


def _lookup(key, catalog):
    try:
        return _fetch(*key, catalog)
    except (
        httpx.HTTPError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RuntimeError,
        InvalidOperation,
    ):
        return {"basis": "unavailable"}


def price_at(row, packs):
    price = row.get("unit_minor")
    for tier in row.get("price_breaks", []):
        if tier["minimum"] <= packs:
            price = tier["unit_minor"]
    return price


def refresh_rows(rows, run, wcp_prices):
    enabled = preferences()
    try:
        links = json.loads(
            (outputs() / "desktop" / "supplier-links" / (run + ".json")).read_bytes()
        )
    except (OSError, ValueError):
        links = {}
    pending = {}
    for row in rows:
        link = links.get(row["id"]) if isinstance(links, dict) else None
        if (
            isinstance(link, dict)
            and isinstance(link.get("vendor"), str)
            and link["vendor"] in SUPPORTED
            and re.fullmatch(r"[A-Za-z0-9-]{1,48}", str(link.get("sku", "")))
        ):
            # A price comparison never changes the signed procurement record.
            for key in (
                "product_url",
                "configure_url",
                "unit_minor",
                "currency",
                "ordered_units",
                "observed_at",
                "units_per_pack",
                "available",
            ):
                row.pop(key, None)
            row.update(
                vendor=link["vendor"],
                sku=str(link["sku"]),
                method="buy",
                basis="unpriced",
                minimum_packs=1,
                pack_multiple=1,
                note="Local listing for this version. Confirm package size and fit.",
            )
        vendor, sku = row.get("vendor"), row.get("sku")
        if not sku or vendor not in SUPPORTED or row["method"] != "buy":
            continue
        if vendor not in enabled or row.get("basis") == "supplier_quote":
            row["lookup_status"] = "off" if vendor not in enabled else "saved_quote"
            continue
        key = (vendor, sku.upper())
        pending.setdefault(key, []).append(row)
    if not pending:
        return
    keys = list(pending)[:48]
    wcp = [sku for vendor, sku in keys if vendor == "wcp"]
    offers = {("wcp", k): v for k, v in wcp_prices(wcp).items()} if wcp else {}
    other = [key for key in keys if key[0] != "wcp"]
    if other:
        from .supplier_catalog import local_offers

        catalog = {x.key: x for x in local_offers()}
        with ThreadPoolExecutor(max_workers=min(5, len(other))) as pool:
            offers.update(zip(other, pool.map(lambda k: _lookup(k, catalog), other), strict=True))
    for key, group in pending.items():
        offer = offers.get(key, {})
        for row in group:
            pack = offer.get("units_per_pack") or row.get("units_per_pack") or 1
            if offer.get("basis") != "vendor_storefront" or row.get("units_per_pack") not in (
                None,
                pack,
            ):
                row["lookup_status"] = "unavailable" if offer else "limit"
                row["note"] = (
                    (row.get("note") or "")
                    + " Live price unavailable. Check any saved price before ordering."
                ).strip()
                continue
            packs = max((row["quantity"] + pack - 1) // pack, row.get("minimum_packs", 1))
            multiple = row.get("pack_multiple", 1)
            ordered = ((packs + multiple - 1) // multiple) * multiple
            row.update(offer)
            row.update(
                ordered_units=ordered,
                units_per_pack=pack,
                unit_minor=price_at(row, ordered),
                lookup_status="live",
            )
