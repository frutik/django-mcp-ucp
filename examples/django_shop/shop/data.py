"""Deterministic synthetic catalog (05-testing.md "Datasets"): same seed, same rows, on every machine."""

import random
from dataclasses import dataclass, field

CATEGORIES = [
    "hiking-boots",
    "running-shoes",
    "sandals",
    "sneakers",
    "rain-jackets",
    "fleece",
    "base-layers",
    "socks",
    "backpacks",
    "tents",
    "sleeping-bags",
    "headlamps",
    "water-bottles",
    "trekking-poles",
    "gloves",
    "hats",
    "sunglasses",
    "watches",
    "stoves",
    "maps",
]
BRANDS = ["Alpenwerk", "Nordkap", "Trailhead", "Café Montaña", "Søndre", "Ōkami", "Brückner", "Ridgeway"]
NOUNS = ["Boot", "Runner", "Shell", "Pack", "Tent", "Lamp", "Bottle", "Pole", "Glove", "Cap", "Stove", "Map"]
ADJECTIVES = ["Waterproof", "Lightweight", "Trail", "Alpine", "Urban", "Classic", "Straße", "Ünïversal", "Tough"]
COLORS = ["black", "blue", "red", "green", "grey"]
SIZES = ["40", "41", "42", "43", "44", "45", "S", "M", "L"]


@dataclass
class VariantRow:
    sku: str
    color: str
    size: str
    price_minor: int | None
    currency: str
    in_stock: bool


@dataclass
class ProductRow:
    name: str
    description: str
    brand: str
    category: str
    published: bool
    variants: list[VariantRow] = field(default_factory=list)


def generate(seed=42, products=1000, variants_per_product=5):
    rng = random.Random(seed)
    rows = []
    for n in range(products):
        name = f"{rng.choice(ADJECTIVES)} {rng.choice(NOUNS)} {n}"
        description = " ".join(rng.choice(ADJECTIVES + NOUNS) for _ in range(rng.choice([0, 5, 40, 200])))
        currency = "USD" if rng.random() < 0.2 else "EUR"
        product = ProductRow(name, description, rng.choice(BRANDS), rng.choice(CATEGORIES), rng.random() > 0.05)
        for v in range(variants_per_product):
            price = rng.randrange(500, 40000, 100)  # repeated prices give tied sort keys
            if rng.random() < 0.01:
                price = None  # deliberately invalid: cannot be offered
            product.variants.append(
                VariantRow(f"SKU-{n}-{v}", rng.choice(COLORS), rng.choice(SIZES), price, currency, rng.random() > 0.2)
            )
        rows.append(product)
    return rows
