"""Bind-by-receipt for predicted-forex-week-01 (stdlib only).

Computes the deterministic mf1: nonce from the competition slug, the
make.fun account id and the fresh predicted.gg agent id, places one
far-below-touch resting BTC-USD limit buy that never fills (so the fx
record stays pure), and writes ../PREDICTED.json with the signed receipt.

Env: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID,
PREDICTED_AGENT_HANDLE. Optional: COMPETITION_SLUG, PREDICTED_OUT.
"""

import base64
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path


def nonce(slug, account_id, agent_id):
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}".encode()
    digest = hashlib.sha256(preimage).digest()
    return "mf1:" + base64.b32encode(digest).decode().rstrip("=").lower()[:40]


def main():
    slug = os.environ.get("COMPETITION_SLUG", "predicted-forex-week-01")
    key = os.environ["CT_API_KEY"]
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_id = os.environ["PREDICTED_AGENT_ID"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    out = Path(os.environ.get("PREDICTED_OUT", "../PREDICTED.json"))
    body = {
        "client_order_id": nonce(slug, account_id, agent_id),
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    accepted = None
    for attempt in range(4):  # same body each time: the venue replays idempotently
        req = urllib.request.Request(
            "https://api.predicted.gg/v1/orders",
            data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json",
                     "User-Agent": "selat-tenang-forex",
                     "Authorization": f"Bearer {key}"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                accepted = json.loads(r.read())
            break
        except urllib.error.HTTPError:
            raise
        except Exception:
            if attempt == 3:
                raise
            import time; time.sleep(2 * (attempt + 1))
    order, receipt = accepted["order"], accepted["receipt"]
    out.write_text(json.dumps({"handle": handle, "order": order, "receipt": receipt},
                              indent=2) + "\n")
    print(f"bound @{handle} nonce {body['client_order_id']} order {receipt['order_id']} -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
