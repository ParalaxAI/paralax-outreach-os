"""Human correction/rejection counts are measured from creator events, never imputed."""


def acceptance_rate(accepted: int, reviewed: int) -> float | None:
    return accepted / reviewed if reviewed else None
