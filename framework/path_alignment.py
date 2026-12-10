"""기존 framework.path_alignment import를 유지한다."""

import sys

from .evaluation import path_alignment

sys.modules[__name__] = path_alignment
