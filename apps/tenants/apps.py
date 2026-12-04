from django.apps import AppConfig


class TenantsConfig(AppConfig):
    name = "apps.tenants"

    def ready(self):
        from . import schema  # noqa: F401  registers the OpenAPI auth scheme
