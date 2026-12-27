"""Sandbox entrypoint: copy PREDICTED.json to /output/PREDICTED.json.

The live bot is python/bot.py and runs outside the sandbox; nothing else
written here is scored.
"""

import pathlib
import shutil


def main() -> int:
    here = pathlib.Path(__file__).resolve().parent
    src = pathlib.Path("/bot/PREDICTED.json")
    if not src.exists():
        src = here / "PREDICTED.json"
    out = pathlib.Path("/output")
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, out / "PREDICTED.json")
    print(f"copied {src} -> {out / 'PREDICTED.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
