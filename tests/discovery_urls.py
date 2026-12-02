from django.urls import include, path

from .test_discovery import server

urlpatterns = [path("", include(server.urls))]
