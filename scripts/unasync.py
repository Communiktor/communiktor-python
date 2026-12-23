"""Writes the synchronous client from the asynchronous one, so that they never differ.

python scripts/unasync.py            writes src/communiktor/_sync.py
python scripts/unasync.py --check    fails when it is not up to date
"""

import re
import sys
from pathlib import Path

folder = Path(__file__).parent.parent / "src" / "communiktor"
source = (folder / "_async.py").read_text()
for pattern, new in [
    (r"\basync def\b", "def"),
    (r"\bawait ", ""),
    (r"\bAsyncIterator\b", "Iterator"),
    (r"\bhttpx\.AsyncClient\b", "httpx.Client"),
    (r"\b_AsyncResource\b", "_Resource"),
    (r"\b__a(enter|exit)__\b", r"__\1__"),
    (r"\baclose\b", "close"),
    (r"\bAsync([A-Z])", r"\1"),
]:
    source = re.sub(pattern, new, source)
source = "# Written by scripts/unasync.py from _async.py: change that one.\n" + source
target = folder / "_sync.py"
if "--check" in sys.argv:
    sys.exit(
        0
        if target.exists() and target.read_text() == source
        else "_sync.py is not up to date: python scripts/unasync.py"
    )
target.write_text(source)
