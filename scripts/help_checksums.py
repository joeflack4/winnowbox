"""Print the checksums of the help service's browser scripts, for ``app/help/scripts.sha256``.

The app passes a script on only when it has the checksum in that file (``app/help/service.py``), so a changed service
can't run other code in the signed-in page. To take in a new version: read the changes to the four scripts, then from
a copy of them that you trust (not from the running service) write the file anew and deploy::

    .venv/bin/python scripts/help_checksums.py PATH_TO_THE_SCRIPTS > app/help/scripts.sha256
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.help.service import STATIC_FILES


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: help_checksums.py FOLDER_WITH_THE_SCRIPTS", file=sys.stderr)
        return 2
    paths = [Path(argv[0]) / name for name in sorted(STATIC_FILES)]
    if missing := [path.name for path in paths if not path.is_file()]:
        print(f"not in that folder: {', '.join(missing)}", file=sys.stderr)
        return 1
    for path in paths:
        print(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
