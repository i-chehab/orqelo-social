from drf_spectacular.extensions import OpenApiAuthenticationExtension


class OrqeloJWTScheme(OpenApiAuthenticationExtension):
    target_class = "apps.tenants.auth.OrqeloJWTAuthentication"
    name = "OrqeloJWT"

    def get_security_definition(self, auto_schema):
        return {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}
