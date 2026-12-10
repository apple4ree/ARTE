"""기존 framework.portfolio import를 유지한다."""

import sys

from .execution import portfolio

sys.modules[__name__] = portfolio
