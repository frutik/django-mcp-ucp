from django.core.management.base import BaseCommand

from shop.opensearch import build_index, client


class Command(BaseCommand):
    help = "Index published products into OpenSearch (OPENSEARCH_URL)."

    def handle(self, *args, **options):
        build_index(client())
        self.stdout.write("Indexed.")
