import argparse
from datetime import UTC, datetime
from time import monotonic, sleep
from uuid import uuid4

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(description="Exercise the local HTTP intake-to-review flow.")
    parser.add_argument("--intake", default="http://127.0.0.1:8001")
    parser.add_argument("--review", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    now = datetime.now(UTC)
    with httpx.Client(timeout=5, trust_env=False) as http:
        accepted = http.post(
            f"{args.intake}/intake",
            json={
                "source": "csr",
                "source_id": f"synthetic/{uuid4()}",
                "received_at": now.isoformat(),
                "subject": "Payment outage: synthetic workflow smoke",
                "body": "<p>Synthetic input only</p>",
                "is_html": True,
                "oem": "mock-oem",
                "job": "mock-job",
            },
        )
        accepted.raise_for_status()
        identity = accepted.json()["item_id"]
        end = monotonic() + 30
        while monotonic() < end:
            response = http.get(f"{args.review}/items/{now.date()}/{identity}")
            if response.status_code == 404:
                sleep(0.5)
                continue
            response.raise_for_status()
            body = response.text
            if not all(
                token in body for token in ("deterministic_p1", "shadow", "Synthetic input only")
            ):
                raise SystemExit("Incorrect durable shadow decision")
            print("Local intake, raw archive, queue, worker and reviewer smoke passed")
            return
        raise SystemExit("Worker did not persist the synthetic decision before the deadline")


if __name__ == "__main__":
    main()
