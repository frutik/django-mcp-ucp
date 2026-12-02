from django.urls import include, path

from .test_server import public, secure

urlpatterns = [path("", include(public.urls)), path("secure/", include(secure.urls))]
