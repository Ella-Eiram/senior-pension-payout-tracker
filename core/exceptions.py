"""Custom exception classes. Each carries the HTTP status code the REST API
returns, so routes never guess: the error handler in app.py reads it."""


class PensionError(Exception):
    """Base class for every error the system raises on purpose."""

    status_code = 400

    def __init__(self, message: str, *, field: str | None = None):
        super().__init__(message)
        self.message = message
        self.field = field

    def to_dict(self) -> dict:
        body = {"error": self.message}
        if self.field:
            body["field"] = self.field
        return body


class ValidationError(PensionError):
    status_code = 400


class AuthenticationError(PensionError):
    status_code = 401


class PermissionDeniedError(PensionError):
    status_code = 403


class NotFoundError(PensionError):
    status_code = 404


class DuplicateRecordError(PensionError):
    status_code = 409


class RecordInUseError(PensionError):
    """The record is referenced by other records (e.g. claims) and cannot be deleted."""

    status_code = 409


class ClaimNotAllowedError(PensionError):
    """The claim breaks a payout rule (schedule closed, wrong barangay...)."""

    status_code = 409


class DuplicateClaimError(ClaimNotAllowedError):
    """The beneficiary already claimed the pension for this period."""


class IneligibleBeneficiaryError(ClaimNotAllowedError):
    """The beneficiary is not eligible (or inactive) and cannot be paid."""


class WrongBarangayError(ClaimNotAllowedError):
    """The beneficiary is listed in a different barangay than the schedule."""


class ExternalServiceError(PensionError):
    status_code = 503


class PSGCServiceError(ExternalServiceError):
    pass


class HolidayServiceError(ExternalServiceError):
    pass


class PipelineError(PensionError):
    status_code = 422


class StageFailedError(PipelineError):
    def __init__(self, stage: str, message: str):
        super().__init__(f"{stage} stage failed: {message}")
        self.stage = stage
