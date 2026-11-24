"""Domain and boundary errors.

Errors are deliberately framework-agnostic: the presentation layer maps them
to HTTP responses via ``status_code``/``detail``, the worker maps them to task
retries.
"""


class DomainError(RuntimeError):
    """Base class for expected business failures."""

    status_code = 500
    code = "DOMAIN_ERROR"

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.__class__.__name__)
        self.detail = message or self.__class__.__name__


class BadRequestError(DomainError):
    """The request payload is syntactically valid but semantically wrong."""

    status_code = 400
    code = "BAD_REQUEST"


class AuthenticationError(DomainError):
    """The access token is missing, expired or malformed."""

    status_code = 401
    code = "UNAUTHORIZED"

    def __init__(self, status_code: int = 401, detail: str = "Unauthorized") -> None:
        super().__init__(detail)
        self.status_code = status_code


class ForbiddenError(DomainError):
    """The caller is authenticated but lacks the required role."""

    status_code = 403
    code = "FORBIDDEN"

    def __init__(self, detail: str = "Forbidden") -> None:
        super().__init__(detail)


class NotFoundError(DomainError):
    """The requested entity does not exist (or is not visible to the caller)."""

    status_code = 404
    code = "NOT_FOUND"


class EntityNotFoundError(NotFoundError):
    def __init__(self, entity: str, identifier: object) -> None:
        super().__init__(f"{entity} {identifier} not found")
        self.entity = entity
        self.identifier = identifier


class ConflictError(DomainError):
    """The current state does not allow the requested transition."""

    status_code = 409
    code = "CONFLICT"

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(message or code)
        self.code = code


class DuplicateEntityError(ConflictError):
    def __init__(self, message: str) -> None:
        super().__init__("CONFLICT", message)


class PersistenceConflictError(ConflictError):
    """A write violated a uniqueness constraint (e.g. a concurrent duplicate insert)."""

    def __init__(self, message: str = "persistence conflict") -> None:
        super().__init__("persistence_conflict", message)


class GenerationError(ConflictError):
    """A generation use case cannot be executed in the current state."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(code, message)


class GenerationLocked(GenerationError):
    """Another worker holds the advisory lock for this service/branch."""

    def __init__(self, key: str) -> None:
        super().__init__("generation_locked", f"generation for {key} is already running")


class ValidationError(DomainError, ValueError):
    """Generated or edited Markdown does not satisfy the domain rules."""

    status_code = 400
    code = "VALIDATION_ERROR"


class TemplateValidationError(ValidationError):
    """A Jinja2 template is unsafe or syntactically invalid."""


class ContextError(DomainError):
    """Repository/catalog context could not be collected."""

    status_code = 502
    code = "BAD_GATEWAY"


class LlmError(DomainError):
    status_code = 502
    code = "BAD_GATEWAY"

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class CryptoNotConfigured(DomainError):
    """The credentials encryption key is missing or invalid."""

    status_code = 400
    code = "BAD_REQUEST"


class TaskPublishError(DomainError):
    """A Celery task could not be published to the broker."""

    status_code = 503
    code = "SERVICE_UNAVAILABLE"


class ServiceUnavailableError(DomainError):
    """A dependency required to accept the request is unavailable."""

    status_code = 503
    code = "SERVICE_UNAVAILABLE"


class UpstreamError(DomainError):
    status_code = 502
    code = "BAD_GATEWAY"

    def __init__(self, service: str, status_code: int, detail: str) -> None:
        super().__init__(f"{service} returned {status_code}: {detail}")
        self.service = service
        self.status_code = status_code
        self.upstream_status = status_code
        self.detail = detail


class UpstreamNotFoundError(UpstreamError):
    status_code = 404
    code = "NOT_FOUND"

    def __init__(self, service: str, detail: str = "not found") -> None:
        super().__init__(service, 404, detail)


class MalformedMessageError(DomainError):
    """An incoming broker message does not match the expected contract."""

    status_code = 422
    code = "VALIDATION_ERROR"
