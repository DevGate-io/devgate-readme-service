"""Generation context: catalog facts, repository files and derived metadata."""

from app.core.services.context.analysis import RepositoryAnalyzer, RepositoryFacts
from app.core.services.context.catalog import CatalogContextLoader, CatalogSnapshot
from app.core.services.context.commands import (
    Command,
    CommandAnalyzer,
    CommandDetector,
)
from app.core.services.context.dependencies import DependencyAnalyzer, DependencyParser
from app.core.services.context.fetcher import ContextFileFetcher
from app.core.services.context.models import (
    CollectedContext,
    ContextLimits,
    ContextRequest,
    FetchedFile,
    RepositoryRef,
)
from app.core.services.context.repository import (
    RepositoryContextLoader,
    RepositorySnapshot,
)
from app.core.services.context.selection import ContextFileSelector
from app.core.services.context.service import ContextService
from app.core.services.context.tree import RepositoryTree, TreeEntry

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
