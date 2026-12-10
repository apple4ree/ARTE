"""기존 framework.canonical import를 유지한다."""

import sys

from .execution import canonical

sys.modules[__name__] = canonical
