"""Expected search results computed in pure Python from the generator's rows, independent of the ORM code.

It restates the shop's documented rules: published only; presentment currency from context (EUR default);
a product matches through ONE variant meeting every variant constraint; categories OR; all query tokens in
name+brand+description (folded); order by (-tokens in name, generation order); variants by (price, order).
"""

from shop.data import generate
from shop.models import fold

ROWS = generate()


def expected(catalog):
    filters = catalog.get("filters") or {}
    currency = ((catalog.get("context") or {}).get("currency") or "EUR").upper()
    if currency not in {"EUR", "USD"}:
        currency, filters = "EUR", {k: v for k, v in filters.items() if k != "price"}
    price = filters.get("price") or {}
    tokens = fold(catalog.get("query") or "").split()
    hits = []
    for index, row in enumerate(ROWS):
        if not row.published:
            continue
        if filters.get("categories") and row.category not in filters["categories"]:
            continue
        text = fold(f"{row.name} {row.brand} {row.description}")
        if not all(t in text for t in tokens):
            continue
        variants = [
            (v.price_minor, i, v.sku)
            for i, v in enumerate(row.variants)
            if v.currency == currency
            and v.price_minor is not None
            and price.get("min", 0) <= v.price_minor <= price.get("max", float("inf"))
            and all(getattr(v, key) == filters[key] for key in ("color", "size", "in_stock") if key in filters)
        ]
        if not variants:
            continue
        score = sum(t in fold(row.name) for t in tokens)
        hits.append((-score, index, row.name, [sku for _, _, sku in sorted(variants)]))
    return [(name, skus) for _, _, name, skus in sorted(hits)]


def satisfies(variant_row, catalog):
    filters = catalog.get("filters") or {}
    price = filters.get("price") or {}
    return (
        variant_row.price_minor is not None
        and price.get("min", 0) <= variant_row.price_minor <= price.get("max", float("inf"))
        and all(getattr(variant_row, k) == filters[k] for k in ("color", "size", "in_stock") if k in filters)
    )


VARIANTS_BY_SKU = {v.sku: v for row in ROWS for v in row.variants}
