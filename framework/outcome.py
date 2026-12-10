"""기존 framework.outcome import를 유지한다."""

import sys

from .evaluation import outcome

sys.modules[__name__] = outcome
