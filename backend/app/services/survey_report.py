"""勘察报告领域服务。

跨模块约束：报告与本项目材料绑定。完备度、批准发布和发布依据必须来自同一份
按模块读取的项目材料，不能把其它项目的已完成记录误当成本项目的依据。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services import publication
from app.store import store


class SurveyReportService(BaseModuleService):
    MODULE = "survey_report"
    ENTITY = "报告编制"
    OPERATION_TERM = "提交校核"
    ACTION_HOLD = None
    LIST_FIELDS = ["报告编号", "所属项目", "报告章节", "编写人", "校核人", "审定人", "报告状态", "备注说明"]
    REQUIRED_FIELDS = ["报告编号", "所属项目", "报告章节"]
    STATUS_ORDER = ["编写中", "待校核", "待审定", "已发布"]
    ACTION_RULES = {"提交校核": "待校核", "审定通过": "待审定", "批准发布": "已发布"}
    NEGATIVE_ACTIONS = []

    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        """发布前只以本项目材料核验完备度，缺项按本项目返回。"""
        if action != "批准发布":
            return None
        project_name = entry.get("所属项目", "")
        completeness = publication.completeness(project_name)
        if not completeness["all_complete"]:
            pending = ",".join(m["module"] for m in completeness["missing"])
            return f"cross_constraint_report_project_{project_name}_incomplete_{pending}"
        return None

    def _assess_project_completeness(self, project_name: str) -> dict[str, Any]:
        """评估项目下各模块的完备程度（按项目归属逐模块读取）。"""
        result = publication.completeness(project_name)
        # 兼容旧接口字段：module_summary 中补上 done 布尔与缺陷项。
        summary: dict[str, Any] = {}
        for mod_key, detail in result["module_summary"].items():
            summary[mod_key] = {
                "count": detail["count"],
                "done": detail["complete"],
                "name": detail["name"],
                "records": detail["records"],
            }
        return {
            "project": result["project"],
            "all_complete": result["all_complete"],
            "incomplete_modules": result["incomplete_modules"],
            "missing": result["missing"],
            "lost": result["lost"],
            "module_summary": summary,
        }

    def _propagate_status_change(
        self, entry: dict[str, Any], action: str, target: str
    ) -> None:
        """批准发布时冻结本次发布依据，并推进发布版本号。"""
        if action != "批准发布":
            return
        snapshot = publication.take_publication_snapshot(entry.get("所属项目", ""))
        record = publication.record_publication(entry, snapshot)
        entry["发布版本号"] = record["发布版本"]
        entry["发布记录id"] = record["id"]
        entry["发布依据"] = snapshot
        entry["发布钻孔"] = snapshot["钻孔编号"]
        entry["发布试验"] = snapshot["试验编号"]
        entry["发布试验版本"] = snapshot["试验版本"]

    def generate_report_summary(self, report_id: int) -> dict[str, Any]:
        """生成勘察报告摘要：完备度与已发布依据分开呈现。"""
        entry = self.get_entry(report_id)
        if not entry:
            return {"error": f"报告 {report_id} 不存在"}
        project_name = entry.get("所属项目", "")
        completeness = self._assess_project_completeness(project_name)
        chain_summary = self.cross_chain_summary(report_id)
        record = publication.publication_for_report(report_id)
        published = entry.get("status") == "已发布"
        return {
            "report": entry,
            "project": project_name,
            "completeness": completeness,
            "missing": completeness["missing"],
            "lost": completeness["lost"],
            "chain_summary": chain_summary,
            "total_modules_checked": len(completeness["module_summary"]),
            "ready_to_publish": completeness["all_complete"],
            "published": published,
            # 已发布报告保留发布当时的孔/试验依据；后续更正不改写历史回执。
            "publication": record,
            "published_basis": record["发布依据"] if record else None,
        }
