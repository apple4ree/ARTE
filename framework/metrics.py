"""기존 framework.metrics import를 유지한다."""

import sys

from .evaluation import metrics

sys.modules[__name__] = metrics
