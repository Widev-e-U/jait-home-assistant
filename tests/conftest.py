"""Test fixtures.

Import the component's pure helper modules without executing the integration's
``__init__.py``, which needs a full Home Assistant install.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

COMPONENT_DIR = Path(__file__).parents[1] / "custom_components" / "jait"

_package = types.ModuleType("custom_components.jait")
_package.__path__ = [str(COMPONENT_DIR)]
sys.modules.setdefault("custom_components.jait", _package)
