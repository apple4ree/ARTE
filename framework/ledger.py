"""기존 framework.ledger import를 유지한다."""

import sys

from .execution import ledger

sys.modules[__name__] = ledger
