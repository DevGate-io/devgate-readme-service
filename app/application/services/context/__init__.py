"""Generation context: catalog facts, repository files and derived metadata."""

from app.application.services.context.analysis import RepositoryAnalyzer, RepositoryFacts
from app.application.services.context.catalog import CatalogContextLoader, CatalogSnapshot
from app.application.services.context.commands import (
    Command,
    CommandAnalyzer,
    CommandDetector,
)
from app.application.services.context.dependencies import DependencyAnalyzer, DependencyParser
from app.application.services.context.fetcher import ContextFileFetcher
from app.application.services.context.models import (
    CollectedContext,
    ContextLimits,
    ContextRequest,
    FetchedFile,
    RepositoryRef,
)
from app.application.services.context.repository import (
    RepositoryContextLoader,
    RepositorySnapshot,
)
from app.application.services.context.selection import ContextFileSelector
from app.application.services.context.service import ContextService
from app.application.services.context.tree import RepositoryTree, TreeEntry

__all__ = [
    "CatalogContextLoader",
    "CatalogSnapshot",
    "CollectedContext",
    "Command",
    "CommandAnalyzer",
    "CommandDetector",
    "ContextFileFetcher",
    "ContextFileSelector",
    "ContextLimits",
    "ContextRequest",
    "ContextService",
    "DependencyAnalyzer",
    "DependencyParser",
    "FetchedFile",
    "RepositoryAnalyzer",
    "RepositoryContextLoader",
    "RepositoryFacts",
    "RepositoryRef",
    "RepositorySnapshot",
    "RepositoryTree",
    "TreeEntry",
]
