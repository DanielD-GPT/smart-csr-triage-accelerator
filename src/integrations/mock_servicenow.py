from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query

from integrations.servicenow import SN_DATE


def create_app(rows: list[dict[str, str]] | None = None) -> FastAPI:
    app = FastAPI(title="Synthetic ServiceNow")
    stamp = (datetime.now(UTC) - timedelta(minutes=5)).strftime(SN_DATE)
    records = (
        rows
        if rows is not None
        else [
            {
                "sys_id": "0" * 31 + "1",
                "number": "INC1001",
                "state": "2",
                "short_description": "Synthetic load failure",
                "description": "Example nightly load failed",
                "sys_updated_on": stamp,
                "closed_at": "",
                "u_oem_name": "example-oem",
                "u_affected_job": "example-load",
            }
        ]
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/now/table/incident")
    async def incidents(
        sysparm_query: str,
        sysparm_fields: str,
        sysparm_limit: Annotated[int, Query(ge=1, le=500)] = 100,
    ) -> dict[str, list[dict[str, str]]]:
        selected = records
        for clause in sysparm_query.split("^"):
            if clause.startswith("sys_updated_on>="):
                selected = [row for row in selected if row["sys_updated_on"] >= clause[16:]]
            elif clause.startswith("sys_updated_on<="):
                selected = [row for row in selected if row["sys_updated_on"] <= clause[16:]]
            elif clause.startswith("sys_id>"):
                selected = [row for row in selected if row["sys_id"] > clause[7:]]
            elif clause != "ORDERBYsys_id":
                raise HTTPException(400, "Unsupported mock query")
        selected = sorted(selected, key=lambda row: row["sys_id"])[:sysparm_limit]
        fields = sysparm_fields.split(",")
        return {"result": [{key: row.get(key, "") for key in fields} for row in selected]}

    return app


app = create_app()
