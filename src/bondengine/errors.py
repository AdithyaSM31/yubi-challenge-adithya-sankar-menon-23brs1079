class BondEngineError(Exception):
    """Base class for every error the engine raises on purpose."""


class InvalidTermSheet(BondEngineError):
    """The term sheet breaks a validation rule."""


class SettlementOutOfRange(BondEngineError):
    """Settlement date is not in [issue_date, maturity_date)."""


class YieldNotFound(BondEngineError):
    """No yield in [Y_MIN, Y_MAX] reproduces the given price."""


class SpreadNotFound(BondEngineError):
    """No z-spread in [Z_MIN, Z_MAX] reproduces the given price."""


class UnsupportedConvention(BondEngineError):
    """A valid but unimplemented convention, e.g. a long first stub."""


class DateOutOfRange(BondEngineError, ValueError):
    """A date calculation went past date.min or date.max."""
