import enum
from typing import Literal

type CommitMode = Literal["direct", "pull_request"]
type TriggerMode = Literal["every_push", "relevant_changes", "manual"]
type GenerationStatus = Literal["queued", "running", "succeeded", "failed", "skipped", "cancelled"]
type CommitStatus = Literal["none", "pending", "committed", "failed", "skipped"]
type ReviewStatus = Literal["none", "pending", "approved", "rejected", "superseded"]
type ProviderKind = Literal["ollama", "openai", "anthropic"]
type GenerationEventLevel = Literal["info", "warning", "error"]
type GenerationTrigger = Literal["push", "manual", "retry"]
type PushTargetStatus = Literal["queued", "done", "skipped", "failed"]


class GenerationStatuses(enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    CANCELLED = "cancelled"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class CommitStatuses(enum.Enum):
    NONE = "none"
    PENDING = "pending"
    COMMITTED = "committed"
    FAILED = "failed"
    SKIPPED = "skipped"


class ReviewStatuses(enum.Enum):
    NONE = "none"
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"
