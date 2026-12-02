from django.urls import include, path

from .test_catalog_search import server

urlpatterns = [path("", include(server.urls))]
