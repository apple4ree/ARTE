"""기존 framework.diagnose import를 유지한다."""

import sys

from .evaluation import diagnose

sys.modules[__name__] = diagnose
