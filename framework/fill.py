"""기존 framework.fill import를 유지한다."""

import sys

from .execution import fill

sys.modules[__name__] = fill
