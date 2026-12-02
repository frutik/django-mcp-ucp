from django.urls import include, path

from .ucp import commerce

urlpatterns = [path("", include(commerce.urls))]
