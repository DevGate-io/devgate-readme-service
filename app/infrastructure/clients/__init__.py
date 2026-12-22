"""HTTP gateways to other DevGate services."""

from app.infrastructure.clients.base import BaseHttpClient
from app.infrastructure.clients.catalog import CatalogClient
from app.infrastructure.clients.integration import IntegrationClient, encode_repo_path
from app.infrastructure.clients.user import UserClient

__all__ = [
    "BaseHttpClient",
    "CatalogClient",
    "IntegrationClient",
    "UserClient",
    "encode_repo_path",
]
