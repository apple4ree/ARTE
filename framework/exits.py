"""기존 framework.exits import를 유지한다."""

import sys

from .execution import exits

sys.modules[__name__] = exits
