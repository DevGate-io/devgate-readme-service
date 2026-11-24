"""Presentation-safe handling of stored credentials."""


def mask_secret(value: str) -> str:
    if len(value) <= 4:
        return "****"
    return f"****{value[-4:]}"
