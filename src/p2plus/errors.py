"""Exception hierarchy. Every error raised on purpose by the platform derives from
P2PlusError, so the command line can show a clear message instead of a traceback."""


class P2PlusError(Exception):
    """Base class for expected, explainable failures."""


class ConfigError(P2PlusError):
    """Settings or a dataset specification are missing or invalid."""


class SourceFileError(P2PlusError):
    """The source data file is missing, unreadable or not the expected file."""


class DataValidationError(P2PlusError):
    """The data broke a blocking validation rule. Carries the findings."""

    def __init__(self, message: str, findings=None):
        super().__init__(message)
        self.findings = findings or []


class DatabaseError(P2PlusError):
    """The database is unreachable or a database step failed."""


class ArtefactMissingError(P2PlusError):
    """A saved pipeline output that a step or page needs does not exist yet."""
