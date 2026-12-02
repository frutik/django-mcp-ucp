"""The merchant side: search the ORM catalog and map rows to official UCP products.

Everything here is merchant code. The protocol (validation, negotiation, envelopes, errors) is the package's.
"""

import logging

from django.db.models import Case, Exists, IntegerField, OuterRef, Prefetch, Q, Value, When

from django_mcp_ucp.catalog import CatalogSearchToolset, CursorCodec, InvalidSearchRequest, SearchPage

from .models import Product, Variant, fold

logger = logging.getLogger(__name__)

PUBLIC_URL = "https://shop.example"
CURRENCIES = {"EUR", "USD"}
DEFAULT_CURRENCY = "EUR"
STANDARD_FILTERS = {"categories", "price"}
# Merchant extensions through search_filters' additionalProperties: not UCP fields.
MERCHANT_FILTERS = {"color": str, "size": str, "in_stock": bool}


def presentment_currency(request):
    currency = (request.get("context") or {}).get("currency")
    return (currency or DEFAULT_CURRENCY).upper()


def parse_filters(request):
    """Validated filters plus any messages. Unknown filters are rejected: never silently dropped."""
    filters = dict(request.get("filters") or {})
    unknown = set(filters) - STANDARD_FILTERS - set(MERCHANT_FILTERS)
    if unknown:
        raise InvalidSearchRequest(f"Unsupported filters: {', '.join(sorted(unknown))}")
    for key, kind in MERCHANT_FILTERS.items():
        if key in filters and not isinstance(filters[key], kind):
            raise InvalidSearchRequest(f"Filter {key} must be a {kind.__name__}")
    messages = []
    if presentment_currency(request) not in CURRENCIES:
        if "price" in filters:  # price_filter.json: MAY ignore when not converted, SHOULD say so
            del filters["price"]
            messages.append(
                {
                    "type": "warning",
                    "code": "price_filter_ignored",
                    "content": "Price filter ignored: prices are only available in EUR and USD.",
                }
            )
    return filters, messages


def matching_variants(request, filters):
    """ONE queryset for every variant constraint, so a product only matches through a single variant that
    satisfies all of them (black 42 + blue 44 never satisfies black 44)."""
    currency = presentment_currency(request)
    if currency not in CURRENCIES:
        currency = DEFAULT_CURRENCY
    variants = Variant.objects.filter(currency=currency, price_minor__isnull=False)
    price = filters.get("price") or {}
    if "min" in price:
        variants = variants.filter(price_minor__gte=price["min"])
    if "max" in price:
        variants = variants.filter(price_minor__lte=price["max"])
    for key in ("color", "size", "in_stock"):
        if key in filters:
            variants = variants.filter(**{key: filters[key]})
    return variants


def search_products(request, filters):
    """Matching products in a stable order (-score, id), with their matching variants prefetched."""
    variants = matching_variants(request, filters)
    products = Product.objects.filter(published=True).filter(Exists(variants.filter(product=OuterRef("pk"))))
    if filters.get("categories"):
        products = products.filter(category__slug__in=filters["categories"])  # OR across listed categories
    tokens = fold(request.get("query") or "").split()
    for token in tokens:
        products = products.filter(search_folded__contains=token)
    score = sum(
        (Case(When(name_folded__contains=t, then=Value(1)), default=Value(0)) for t in tokens),
        Value(0, output_field=IntegerField()),
    )
    return (
        products.annotate(score=score)
        .select_related("category")
        .prefetch_related(Prefetch("variants", queryset=variants.order_by("price_minor", "id"), to_attr="matching"))
        .order_by("-score", "id")
    )


def to_ucp_product(product):
    """Official `product.json` shape. Returns None (and logs) for a record that cannot be offered."""
    variants = [v for v in product.matching if v.price_minor is not None]
    if not variants:
        logger.warning("Product %s has no offerable variant; skipped", product.pk)
        return None
    prices = [{"amount": v.price_minor, "currency": v.currency} for v in variants]
    options = {"Color": [], "Size": []}
    for v in variants:
        for name, label in (("Color", v.color), ("Size", v.size)):
            if label not in options[name]:
                options[name].append(label)
    return {
        "id": f"prod_{product.pk}",
        "title": product.name,
        "description": {"plain": product.description},
        "url": f"{PUBLIC_URL}/products/{product.pk}",
        "categories": [{"value": product.category.slug, "taxonomy": "merchant"}],
        "price_range": {"min": min(prices, key=lambda p: p["amount"]), "max": max(prices, key=lambda p: p["amount"])},
        "options": [{"name": n, "values": [{"label": label} for label in labels]} for n, labels in options.items()],
        "variants": [
            {
                "id": f"var_{v.pk}",
                "sku": v.sku,
                "title": f"{v.color} / {v.size}",
                "description": {"plain": f"{product.name}, {v.color}, size {v.size}"},
                "price": {"amount": v.price_minor, "currency": v.currency},
                "availability": {"available": v.in_stock, "status": "in_stock" if v.in_stock else "out_of_stock"},
                "options": [{"name": "Color", "label": v.color}, {"name": "Size", "label": v.size}],
            }
            for v in variants  # cheapest matching variant first: the featured one
        ],
        "metadata": {"brand": product.brand},
    }


class ShopCatalog(CatalogSearchToolset):
    codec = CursorCodec(namespace="example-shop")

    def _search(self, request, context):
        filters, messages = parse_filters(request)
        products = search_products(request, filters)
        after = self.codec.decode(request, context)
        if after is not None:
            score, last_id = after
            products = products.filter(Q(score__lt=score) | Q(score=score, id__gt=last_id))
        limit = request["pagination"]["limit"]
        page = list(products[: limit + 1])
        has_next = len(page) > limit
        page = page[:limit]
        pagination = {"has_next_page": has_next}
        if has_next:
            pagination["cursor"] = self.codec.encode([page[-1].score, page[-1].pk], request, context)
        mapped = [p for p in map(to_ucp_product, page) if p is not None]
        return SearchPage(products=mapped, pagination=pagination, messages=messages)
