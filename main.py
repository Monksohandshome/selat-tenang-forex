"""`PREDICTED.json` at the repo root binds the fresh predicted.gg agent to
this entry by signed receipt; the sandbox entrypoint `main.py` copies it
to `/output/PREDICTED.json`.

Selat Tenang Forex: steady live forex paper bot for predicted-forex-week-01.
Runs one rebalance pass per invocation (cron-friendly) against
https://api.predicted.gg. Prices come from Kraken's public hourly OHLC
(no key); predicted.gg itself serves no quotes.
"""

from pathlib import Path
import shutil

here = Path(__file__).resolve().parent
src = here / "PREDICTED.json"
out = Path("/output")
out.mkdir(parents=True, exist_ok=True)
shutil.copyfile(src, out / "PREDICTED.json")
print(f"copied {src} -> {out / 'PREDICTED.json'}")
