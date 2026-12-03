from decimal import ROUND_HALF_EVEN, localcontext

PREC = 34  # significant digits, same as IEEE decimal128


def engine_context():
    """Every Decimal computation in the engine runs inside `with engine_context():`."""
    return localcontext(prec=PREC, rounding=ROUND_HALF_EVEN)
