"""Write the OpenAPI document that packages/contracts commits.

Usage: python -m covlens.api.export_openapi OUT.json
"""

import json
import sys
from pathlib import Path

from covlens.api.main import create_app


def main() -> None:
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(create_app().openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
