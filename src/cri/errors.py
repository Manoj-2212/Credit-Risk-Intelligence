"""Exception hierarchy. Every error raised on purpose by the platform derives from
CRIError, so the command line can show a clear message instead of a traceback."""


class CRIError(Exception):
    """Base class for expected, explainable failures."""


class ConfigError(CRIError):
    """Settings or a dataset specification are missing or invalid."""


class SourceFileError(CRIError):
    """The source data file is missing, unreadable or not the expected file."""


class DataValidationError(CRIError):
    """The data broke a blocking validation rule. Carries the findings."""

    def __init__(self, message: str, findings=None):
        super().__init__(message)
        self.findings = findings or []


class DatabaseError(CRIError):
    """The database is unreachable or a database step failed."""


class ArtefactMissingError(CRIError):
    """A saved pipeline output that a step or page needs does not exist yet."""
