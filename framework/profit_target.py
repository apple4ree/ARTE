"""기존 framework.profit_target import를 유지한다."""

import sys

from .evaluation import profit_target

sys.modules[__name__] = profit_target
