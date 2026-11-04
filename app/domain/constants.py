"""Domain-wide constants shared by the application and infrastructure layers."""

# audit-service stores actorId as UUID; use the same system id as daily-summary.
SYSTEM_ACTOR = "00000000-0000-0000-0000-000000000000"
SYSTEM_ACTOR_LABEL = "readme-worker@devgate.local"

DEFAULT_BRANCH = "main"
DEFAULT_OUTPUT_PATH = "README.md"
DEFAULT_COMMIT_MARKER = "[devgate-readme]"
DEFAULT_COOLDOWN_SECONDS = 120
DEFAULT_LANGUAGE = "ru"
BUILTIN_TEMPLATE_NAME = "builtin-default"

# Audit actions. Keep in sync with devgate-audit-service models/Action.kt.
AUDIT_SETTINGS_UPDATED = "readme.settings.updated"
AUDIT_TEMPLATE_CREATED = "readme.template.created"
AUDIT_TEMPLATE_UPDATED = "readme.template.updated"
AUDIT_TEMPLATE_DELETED = "readme.template.deleted"
AUDIT_GENERATED = "readme.generated"
AUDIT_GENERATION_FAILED = "readme.generation.failed"
AUDIT_REVIEW_REQUESTED = "readme.review.requested"
AUDIT_REVIEW_APPROVED = "readme.review.approved"
AUDIT_REVIEW_REJECTED = "readme.review.rejected"
AUDIT_REVIEW_EDITED = "readme.review.edited"

# Roles allowed to edit/approve/reject generated READMEs.
REVIEWER_ROLES = frozenset({"ADMIN", "MANAGER", "DEVOPS"})
