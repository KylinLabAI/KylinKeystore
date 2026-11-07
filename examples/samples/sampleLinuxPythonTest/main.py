"""Thin entry point for `sampleLinuxPythonTest`.

The CLI + self-test implementation is shared by every Python sample and lives in
`../_shared/python/sample.py`; this file only makes the sample runnable on its
own (`python3 main.py --self-test`) by wiring the wrapper and the shared module
onto `sys.path`.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SAMPLES = HERE.parent
sys.path.insert(0, str(SAMPLES / "_shared" / "python"))
sys.path.insert(0, str(SAMPLES.parent.parent / "wrappers" / "python"))

from sample import main  # noqa: E402 - after sys.path wiring

if __name__ == "__main__":
    raise SystemExit(main())
