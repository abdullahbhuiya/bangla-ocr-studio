"""Print the few libraries that the automation itself needs, with their checksums from requirements.lock.

    python scripts/automation_tools.py > tools.txt
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.config import lock_for

print(lock_for(("cryptography", "cffi", "pycparser", "packaging", "certifi")))
