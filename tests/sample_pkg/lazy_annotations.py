"""Python 3.14+ only: an annotation naming an import made only for type checkers."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from decimal import Decimal


def convert(amount: Decimal, *, places=2):  # noqa: F821 - evaluated lazily
    pass
