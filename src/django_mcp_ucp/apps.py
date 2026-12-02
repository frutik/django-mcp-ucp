from django.apps import AppConfig


class DjangoMcpUcpConfig(AppConfig):
    name = "django_mcp_ucp"
    verbose_name = "UCP over MCP"

    def ready(self):
        from . import checks  # noqa: F401 - registers system checks
