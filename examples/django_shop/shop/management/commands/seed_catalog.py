from django.core.management.base import BaseCommand
from django.db import transaction

from shop.data import CATEGORIES, generate
from shop.models import Category, Product, Variant


def load_catalog(seed=42, products=1000):
    with transaction.atomic():
        Variant.objects.all().delete()
        Product.objects.all().delete()
        Category.objects.all().delete()
        categories = {
            slug: Category.objects.create(slug=slug, name=slug.replace("-", " ").title()) for slug in CATEGORIES
        }
        for row in generate(seed, products):
            product = Product.objects.create(
                name=row.name,
                description=row.description,
                brand=row.brand,
                category=categories[row.category],
                published=row.published,
            )
            Variant.objects.bulk_create(Variant(product=product, **vars(v)) for v in row.variants)


class Command(BaseCommand):
    help = "Load the deterministic synthetic catalog."

    def add_arguments(self, parser):
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--products", type=int, default=1000)

    def handle(self, *args, seed, products, **options):
        load_catalog(seed, products)
        self.stdout.write(f"Seeded {products} products.")
