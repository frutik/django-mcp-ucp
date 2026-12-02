from django.apps import apps
from django.core.management import call_command


def test_app_loads_and_system_checks_pass():
    assert apps.get_app_config("django_mcp_ucp").name == "django_mcp_ucp"
    call_command("check")
