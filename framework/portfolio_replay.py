"""기존 framework.portfolio_replay import를 유지한다."""

import sys

from .execution import portfolio_replay

sys.modules[__name__] = portfolio_replay
