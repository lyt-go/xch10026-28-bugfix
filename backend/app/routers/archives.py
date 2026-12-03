"""档案库事实接口：分开呈现“实归档”和“仅接件”两种事实。

档案库是报告工作台之外的登记系统。报告工作台只能回查它，不能替代它。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.services.data_archive import (
    DataArchiveService,
    REPOSITORY_KEY,
    repository_entries,
)
from app.store import store

router = APIRouter(prefix="/api/archives", tags=["档案库事实"])


class RepositoryFact(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)


@router.get("/repository")
def list_repository() -> dict[str, Any]:
    """分别列出档案库的实归档与仅接件。"""
    return DataArchiveService().list_repository()


@router.get("/intakes")
def list_intakes() -> dict[str, Any]:
    """报告工作台的接件申请清单（含接件号与冻结的发布依据版本）。"""
    return {"items": DataArchiveService().list_intakes()}


@router.post("/repository")
def register_repository_fact(payload: RepositoryFact) -> dict[str, Any]:
    """档案库登记一条事实：实归档或仅接件。

    ``归档状态`` 取 ``实归档`` 或 ``仅接件``；实归档必须写明实际使用的
    ``发布版本`` 与 ``试验版本``，仅接件只需材料清单对应的版本。
    """
    values = payload.values
    intake_no = str(values.get("接件号") or "").strip()
    if not intake_no:
        return {"ok": False, "message": "缺少接件号"}
    status = str(values.get("归档状态") or values.get("status") or "").strip()
    if status not in ("实归档", "仅接件"):
        return {"ok": False, "message": "归档状态只能为实归档或仅接件"}

    rows = repository_entries()
    row = next((r for r in rows if r.get("接件号") == intake_no), None)
    if row is None:
        row = {
            "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
            "接件号": intake_no,
        }
        rows.append(row)
    row.update(
        {
            "报告编号": values.get("报告编号"),
            "报告id": values.get("报告id"),
            "归档状态": status,
            "发布版本": values.get("发布版本"),
            "试验版本": values.get("试验版本") or {},
            "归档日期": values.get("归档日期"),
        }
    )
    store.aux_set(REPOSITORY_KEY, rows)
    return {"ok": True, "message": "档案库事实已登记", "entry": row}
