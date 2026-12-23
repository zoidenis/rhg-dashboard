class WorkError(Exception):
    """A refusal the person can act on. code: the key the screens translate; extra: what helps them go on."""

    def __init__(self, status, code, message, **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra


def bad(code, message, **extra):
    return WorkError(400, code, message, **extra)


def denied(message="Nuk keni leje për këtë veprim."):
    return WorkError(403, "forbidden", message)


def missing():
    # the same answer for a task that does not exist and one the person may not see
    return WorkError(404, "not_found", "Nuk u gjet, ose nuk keni leje ta shihni.")
