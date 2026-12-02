"""The OpenSearch backend behind the same protocol: same client requests, same mapping, different ranking.

Runs only with OPENSEARCH_URL set (see README). Browse-only tasks must equal the oracle exactly. Text queries
use BM25 token matching, stricter than the ORM's substring rule, so their results must be a subset of the
oracle's, with identical variants.
"""

import os

import pytest

from .oracle import VARIANTS_BY_SKU, expected
from .test_shop import run, tasks, walk_all

pytestmark = [
    pytest.mark.skipif(not os.environ.get("OPENSEARCH_URL"), reason="needs OPENSEARCH_URL"),
    pytest.mark.urls("tests.opensearch_urls"),
    pytest.mark.django_db(transaction=True),
]


@pytest.fixture
def indexed(seeded, django_db_blocker):
    from shop.opensearch import build_index, client

    from .opensearch_urls import TEST_INDEX

    with django_db_blocker.unblock():
        build_index(client(), TEST_INDEX)
    yield
    client().indices.delete(index=TEST_INDEX)


def test_same_tasks_through_opensearch(indexed):
    all_tasks = tasks()

    async def everything(session):
        return [await walk_all(session, catalog) for catalog in all_tasks]

    results = run(everything)
    nonempty_queries = 0
    for catalog, pages in zip(all_tasks, results, strict=True):
        got = [(p["title"], [v["sku"] for v in p["variants"]]) for page in pages for p in page["products"]]
        titles = [title for title, _ in got]
        assert len(titles) == len(set(titles)), catalog  # no duplicates across pages
        oracle = expected(catalog)
        if not (catalog.get("query") or "").strip():
            assert got == oracle, catalog  # browsing: same products, order and variants as the ORM backend
            continue
        by_title = dict(oracle)
        for title, skus in got:  # BM25 may match fewer products, never different or wrong ones
            assert by_title.get(title) == skus, (catalog, title)
        nonempty_queries += bool(got)
        for page in pages:
            for product in page["products"]:
                for variant in product["variants"]:
                    row = VARIANTS_BY_SKU[variant["sku"]]
                    assert variant["price"] == {"amount": row.price_minor, "currency": row.currency}
    assert nonempty_queries >= 20
