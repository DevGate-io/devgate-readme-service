"""HTTP gateways to other DevGate services."""

from app.infrastructure.clients.http import (
    BaseHttpClient,
    CatalogClient,
    IntegrationClient,
    UserClient,
    encode_repo_path,
)

__all__ = [
    "BaseHttpClient",
    "CatalogClient",
    "IntegrationClient",
    "UserClient",
    "encode_repo_path",
]
