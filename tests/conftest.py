import sys
from pathlib import Path

import yaml

# Test modules in subdirectories import tests/private_values.py and tests/flux_build.py.
sys.path.insert(0, str(Path(__file__).resolve().parent))

# yaml.safe_load through libyaml: the same objects, read faster.
yaml.SafeLoader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
