"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务。

跨模块增强端点：
  GET /api/cross/chain/{module}/{entry_id}  — 全链路追溯
  GET /api/cross/summary/{module}           — 模块数据汇总
  GET /api/borehole/{bh_id}/chain           — 钻孔完整数据链路
  GET /api/report/{report_id}/completeness  — 报告完备度
  GET /api/equipment/readiness              — 设备就绪状态
  GET /api/quality/audit                    — 质量审计
"""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas import ActionPayload, ActionResult, EntryPayload, PageResult
from app.services import service_for, publication_service
from app.services.borehole_record import BoreholeRecordService
from app.services.survey_report import SurveyReportService
from app.services.equipment_calib import EquipmentCalibService
from app.services.quality_check import QualityCheckService

router = APIRouter(prefix="/api", tags=["业务资源"])


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


# ---- 基础CRUD ----

@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, total = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> StreamingResponse:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, _ = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [item.get("id"), *(item.get(field, "") for field in service.LIST_FIELDS),
                  item.get("status", "")]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{module}.csv"'},
    )


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在或已归档")
    return entry


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload) -> ActionResult:
    service = require_service(module)
    entry, missing = service.create_entry(payload.values)
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message=f"{service.ENTITY}已登记", entry=entry)


@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(module: str, entry_id: int, payload: ActionPayload) -> ActionResult:
    service = require_service(module)
    entry, message = service.run_action(
        entry_id, payload.action.strip(), payload.remark, payload.values
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


# ---- 跨模块增强端点 ----

@router.get("/cross/chain/{module}/{entry_id}")
def cross_chain(module: str, entry_id: int) -> dict[str, Any]:
    """全链路追溯：从指定记录追溯到顶级的完整体链路。"""
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在")
    return service.validate_full_chain(entry)


@router.get("/cross/summary/{module}")
def cross_summary(
    module: str,
    entry_id: int | None = Query(default=None),
) -> dict[str, Any]:
    """模块跨模块数据汇总。"""
    service = require_service(module)
    return service.cross_chain_summary(entry_id)


@router.get("/borehole/{borehole_id}/chain")
def borehole_chain(borehole_id: str) -> dict[str, Any]:
    """钻孔完整数据链路查询。"""
    service = BoreholeRecordService()
    return service.query_borehole_with_chain(borehole_id)


@router.get("/report/{report_id}/completeness")
def report_completeness(report_id: int) -> dict[str, Any]:
    """报告完备度评估（只按本项目材料计算）。"""
    service = SurveyReportService()
    return service.generate_report_summary(report_id)


@router.get("/report/{report_id}/publication")
def report_publication(report_id: int) -> dict[str, Any]:
    """报告本次发布依据：发布时冻结的钻孔与试验版本。"""
    service = SurveyReportService()
    entry = service.get_entry(report_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"报告编制 {report_id} 不存在")
    record = publication_service.publication_for_report(report_id)
    return {
        "report": entry,
        "publication": record,
        "published_basis": record["发布依据"] if record else None,
    }


@router.get("/in-situ/{entry_id}/corrections")
def in_situ_corrections(entry_id: int) -> dict[str, Any]:
    """原位测试的更正登记与当前生效版本。"""
    service = require_service("in_situ_test")
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"测试记录 {entry_id} 不存在")
    test_id = str(entry.get("测试编号", ""))
    return {
        "test": entry,
        "corrections": [
            c for c in publication_service.corrections() if c.get("测试编号") == test_id
        ],
        "effective_version": publication_service.effective_test_version(entry),
    }


@router.get("/equipment/readiness")
def equipment_readiness() -> dict[str, Any]:
    """设备就绪状态。"""
    service = EquipmentCalibService()
    return service.check_equipment_readiness()


@router.get("/quality/audit")
def quality_audit() -> dict[str, Any]:
    """全模块质量审计。"""
    service = QualityCheckService()
    return service.audit_all_modules()