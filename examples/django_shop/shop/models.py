from django.db import models


def fold(text):
    """The one text-matching rule: Unicode case folding. Search and the test oracle both use it."""
    return " ".join(text.casefold().split())


class Category(models.Model):
    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=100)


class Product(models.Model):
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    brand = models.CharField(max_length=100)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    published = models.BooleanField(default=True)
    # Folded copies, so the database compares already-folded text (SQLite LIKE only folds ASCII).
    name_folded = models.TextField(editable=False, default="")
    search_folded = models.TextField(editable=False, default="")

    def save(self, *args, **kwargs):
        self.name_folded = fold(self.name)
        self.search_folded = fold(f"{self.name} {self.brand} {self.description}")
        super().save(*args, **kwargs)


class Variant(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    sku = models.CharField(max_length=64, unique=True)
    color = models.CharField(max_length=40)
    size = models.CharField(max_length=10)
    # Nullable on purpose: the synthetic catalog contains records that cannot be offered (no price).
    price_minor = models.PositiveIntegerField(null=True)
    currency = models.CharField(max_length=3)
    in_stock = models.BooleanField(default=True)
