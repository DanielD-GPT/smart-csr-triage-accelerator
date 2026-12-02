import argparse
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, ValidationError

from jobs.evaluation import Criteria, Metric, failures


class SignedDailyMetrics(BaseModel):
    validation_day: date
    human_verified: bool
    false_suppressions: int
    metrics: dict[str, Metric]


def gate(path: Path, criteria: Criteria, last_day: date) -> list[str]:
    issues: list[str] = []
    for offset in range(criteria.consecutive_days):
        day = last_day - timedelta(days=offset)
        report = path / f"{day}.json"
        try:
            evidence = SignedDailyMetrics.model_validate_json(report.read_bytes())
        except (OSError, ValidationError):
            issues.append(f"{day}: verified daily report missing or invalid")
            continue
        if (
            evidence.validation_day != day
            or not evidence.human_verified
            or evidence.false_suppressions != 0
        ):
            issues.append(f"{day}: unverified evidence or false suppression")
        issues.extend(f"{day}: {issue}" for issue in failures(evidence.metrics, criteria))
    return issues


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Report evidence readiness; never change run mode."
    )
    parser.add_argument("reports", type=Path)
    parser.add_argument("--criteria", type=Path, default=Path("config/success_criteria.yaml"))
    parser.add_argument(
        "--last-day", type=date.fromisoformat, default=datetime.now(UTC).date() - timedelta(days=1)
    )
    args = parser.parse_args()
    criteria = Criteria.load(args.criteria)
    errors = gate(args.reports, criteria, args.last_day)
    if errors:
        print("\n".join(errors))
        raise SystemExit(1)
    print(f"Evidence passed for {criteria.consecutive_days} days. Seek approval for assisted mode.")


if __name__ == "__main__":
    main()
