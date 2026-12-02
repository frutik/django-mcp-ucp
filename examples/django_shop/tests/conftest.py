import pytest
from django.core.management import call_command


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup, django_db_blocker):
    with django_db_blocker.unblock():
        call_command("seed_catalog")


@pytest.fixture
def seeded(django_db_blocker):
    """Transactional tests truncate tables when they finish; re-seed for the next one if needed."""
    from shop.models import Product

    with django_db_blocker.unblock():
        if not Product.objects.exists():
            call_command("seed_catalog")
