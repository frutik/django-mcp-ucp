"""The same shop on OpenSearch: BM25 ranking, nested same-variant filters, search_after pagination.

Only the merchant side changes. The protocol package, the request and the mapping are the same as the ORM
backend's (`shop.catalog`). Requires `opensearch-py` (requirements-opensearch.txt) and OPENSEARCH_URL.
"""

import os
from types import SimpleNamespace

from django_mcp_ucp.catalog import CatalogSearchToolset, CursorCodec, SearchPage

from .catalog import CURRENCIES, DEFAULT_CURRENCY, parse_filters, presentment_currency, to_ucp_product
from .models import Product

INDEX = "shop-products"
MAPPING = {
    "properties": {
        "product_id": {"type": "long"},
        "name": {"type": "text"},
        "brand": {"type": "text"},
        "description": {"type": "text"},
        "category": {"type": "keyword"},
        "variants": {
            "type": "nested",
            "properties": {
                "variant_id": {"type": "long"},
                "sku": {"type": "keyword"},
                "color": {"type": "keyword"},
                "size": {"type": "keyword"},
                "price_minor": {"type": "long"},
                "currency": {"type": "keyword"},
                "in_stock": {"type": "boolean"},
            },
        },
    }
}


def client():
    from opensearchpy import OpenSearch

    return OpenSearch(os.environ.get("OPENSEARCH_URL", "http://localhost:9200"), timeout=5)


def build_index(os_client, index=INDEX):
    """(Re)index published products from the ORM."""
    from opensearchpy.helpers import bulk

    if os_client.indices.exists(index=index):
        os_client.indices.delete(index=index)
    os_client.indices.create(index=index, body={"settings": {"number_of_shards": 1}, "mappings": MAPPING})
    products = Product.objects.filter(published=True).select_related("category").prefetch_related("variants")
    actions = (
        {
            "_index": index,
            "_id": p.pk,
            "product_id": p.pk,
            "name": p.name,
            "brand": p.brand,
            "description": p.description,
            "category": p.category.slug,
            "variants": [
                {
                    "variant_id": v.pk,
                    "sku": v.sku,
                    "color": v.color,
                    "size": v.size,
                    "price_minor": v.price_minor,
                    "currency": v.currency,
                    "in_stock": v.in_stock,
                }
                for v in p.variants.all()
            ],
        }
        for p in products.iterator(chunk_size=500)
    )
    bulk(os_client, actions, refresh=True)


class OpenSearchCatalog(CatalogSearchToolset):
    codec = CursorCodec(namespace="example-shop-opensearch")

    def __init__(self, *args, os_client=None, index=INDEX, **kwargs):
        super().__init__(*args, **kwargs)
        self.os_client, self.index = os_client or client(), index

    def _search(self, request, context):
        filters, messages = parse_filters(request)
        currency = presentment_currency(request)
        currency = currency if currency in CURRENCIES else DEFAULT_CURRENCY
        # Every variant constraint in ONE nested clause: the same variant must satisfy all of them.
        variant = [{"term": {"variants.currency": currency}}, {"exists": {"field": "variants.price_minor"}}]
        price = filters.get("price") or {}
        bounds = {op: price[key] for key, op in (("min", "gte"), ("max", "lte")) if key in price}
        if bounds:
            variant.append({"range": {"variants.price_minor": bounds}})
        variant += [{"term": {f"variants.{k}": filters[k]}} for k in ("color", "size", "in_stock") if k in filters]
        nested = {
            "nested": {
                "path": "variants",
                "query": {"bool": {"filter": variant}},
                "inner_hits": {"size": 100, "sort": [{"variants.price_minor": "asc"}, {"variants.variant_id": "asc"}]},
            }
        }
        product_filters = [nested]
        if filters.get("categories"):
            product_filters.append({"terms": {"category": filters["categories"]}})
        query = (request.get("query") or "").strip()
        must = (
            {"multi_match": {"query": query, "fields": ["name^3", "brand^2", "description"], "operator": "and"}}
            if query
            else {"match_all": {}}
        )
        limit = request["pagination"]["limit"]
        body = {
            "size": limit + 1,
            "query": {"bool": {"must": must, "filter": product_filters}},
            "sort": [{"_score": "desc"}, {"product_id": "asc"}],  # product_id: stable tie-breaker
            "track_scores": True,
            "_source": ["product_id", "name", "brand", "description", "category"],
        }
        after = self.codec.decode(request, context)
        if after is not None:
            body["search_after"] = after
        hits = self.os_client.search(index=self.index, body=body)["hits"]["hits"]
        has_next = len(hits) > limit
        hits = hits[:limit]
        pagination = {"has_next_page": has_next}
        if has_next:
            pagination["cursor"] = self.codec.encode(hits[-1]["sort"], request, context)
        mapped = [p for p in map(_as_product, hits) if p is not None]
        return SearchPage(products=mapped, pagination=pagination, messages=messages)


def _as_product(hit):
    """Adapt a hit to the attributes `to_ucp_product` reads, so both backends share one mapping."""
    source = hit["_source"]
    variants = [
        SimpleNamespace(
            pk=v["variant_id"], **{k: v[k] for k in ("sku", "color", "size", "price_minor", "currency", "in_stock")}
        )
        for v in (inner["_source"] for inner in hit["inner_hits"]["variants"]["hits"]["hits"])
    ]
    product = SimpleNamespace(
        pk=source["product_id"],
        name=source["name"],
        brand=source["brand"],
        description=source["description"],
        category=SimpleNamespace(slug=source["category"]),
        matching=variants,
    )
    return to_ucp_product(product)
