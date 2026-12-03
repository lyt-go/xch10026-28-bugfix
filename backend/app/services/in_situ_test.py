"""原位测试领域服务：跨模块约束 — 测试以钻孔为操作场地，测试数据联动承载力分析。

更正流程：
  登记更正  → 在不改动已签发报告交付范围的前提下登记原始读值的更正；
  复核更正  → 复核通过后生成新的试验版本，此后新的接件才可使用新版本。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services import publication
from app.store import store


class InSituTestService(BaseModuleService):
    MODULE = "in_situ_test"
    ENTITY = "测试记录"
    OPERATION_TERM = "开始测试"
    ACTION_HOLD = None
    LIST_FIELDS = ["测试编号", "测试钻孔", "测试类型", "测试深度", "测试结果", "操作人", "测试日期", "备注说明"]
    REQUIRED_FIELDS = ["测试编号", "测试钻孔", "测试类型"]
    STATUS_ORDER = ["待测试", "已测试", "已记录", "异常数据"]
    ACTION_RULES = {
        "开始测试": "已测试",
        "记录数据": "已记录",
        "标记异常": "异常数据",
        "登记更正": "已记录",
        "复核更正": "已记录",
    }
    NEGATIVE_ACTIONS = []

    def _create_entry(self, values: dict[str, Any]):
        entry, missing = super()._create_entry(values)
        if entry is not None:
            entry.setdefault("版本号", 1)
        return entry, missing

    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        """开始测试前钻孔须已钻进；记录数据前设备须已标定。"""
        if action == "开始测试":
            bh_id = entry.get("测试钻孔", "")
            bh_rows = store.rows("borehole_record")
            bh = next((r for r in bh_rows if r.get("钻孔编号") == bh_id), None)
            if not bh:
                return f"cross_constraint_in_situ_{bh_id}_borehole_not_found"
            if bh.get("status") == "待开孔":
                return f"cross_constraint_in_situ_{bh_id}_borehole_not_started"
        if action == "记录数据":
            equip_rows = store.rows("equipment_calib")
            valid_equip = any(
                r.get("status") == "已标定" and not r.get("abnormal")
                for r in equip_rows
            )
            if not valid_equip and equip_rows:
                return f"cross_constraint_in_situ_no_valid_equipment"
        return None

    def _propagate_status_change(
        self, entry: dict[str, Any], action: str, target: str
    ) -> None:
        """标记异常时，联动将钻孔标记为异常。"""
        if action == "标记异常":
            bh_id = entry.get("测试钻孔", "")
            with store.edit("borehole_record"):
                bh_rows = store.rows("borehole_record")
                for bh in bh_rows:
                    if bh.get("钻孔编号") == bh_id:
                        bh["abnormal"] = True
                        break

    # ------------ 更正流程 ------------

    def _run_action(
        self,
        entry_id: int,
        action: str,
        remark: str | None = None,
        values: dict[str, Any] | None = None,
    ):
        values = values or {}
        if action == "登记更正":
            return self.register_correction(
                entry_id, corrected_value=values.get("更正后结果")
            )
        if action == "复核更正":
            return self.review_correction(entry_id)
        return super()._run_action(entry_id, action, remark, values)

    def register_correction(
        self, entry_id: int, corrected_value: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        """登记一次数值更正；复核前保持原版本可交付、不可用于新接件。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        test_id = str(entry.get("测试编号", ""))
        if not test_id:
            return None, "缺少测试编号，无法登记更正"
        corrected_value = str(
            corrected_value
            or entry.get("_更正后结果")
            or entry.get("更正后结果")
            or ""
        ).strip()
        if not corrected_value:
            return None, "缺少更正后结果，无法登记更正"

        rows = publication.corrections()
        if any(
            c.get("测试编号") == test_id and c.get("status") == "已登记"
            for c in rows
        ):
            return None, f"原位测试 {test_id} 已有待复核的更正"

        versions = [int(c.get("版本号", 1)) for c in rows if c.get("测试编号") == test_id]
        next_version = max(versions, default=int(entry.get("版本号", 1) or 1)) + 1
        correction = {
            "id": max((int(c.get("id", 0)) for c in rows), default=0) + 1,
            "测试编号": test_id,
            "测试id": entry.get("id"),
            "测试钻孔": entry.get("测试钻孔"),
            "更正前结果": entry.get("测试结果", ""),
            "更正后结果": corrected_value,
            "版本号": next_version,
            "status": "已登记",
        }
        rows.append(correction)
        store.aux_set(publication.CORRECTIONS_KEY, rows)

        # 原始读值仍保留原版本，直到复核通过才切换；已签发报告的快照不受影响。
        entry["更正状态"] = "待复核"
        entry["待更正版本"] = next_version
        entry["pending"] = True
        return entry, f"测试记录已登记更正，待复核后发布版本 {next_version}"

    def review_correction(self, entry_id: int):
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        test_id = str(entry.get("测试编号", ""))
        rows = publication.corrections()
        pending = [
            c for c in rows
            if c.get("测试编号") == test_id and c.get("status") == "已登记"
        ]
        if not pending:
            return None, f"原位测试 {test_id} 没有待复核的更正"
        correction = max(pending, key=lambda c: int(c.get("id", 0)))
        correction["status"] = "已复核"
        store.aux_set(publication.CORRECTIONS_KEY, rows)

        entry["测试结果"] = correction.get("更正后结果", entry.get("测试结果", ""))
        entry["版本号"] = int(correction.get("版本号", 1))
        entry["更正状态"] = "已复核"
        entry["pending"] = False
        entry["abnormal"] = False
        return entry, f"测试记录更正已复核，发布版本 {entry['版本号']}"

    def get_tests_for_bearing_capacity(self, borehole_id: str) -> list[dict[str, Any]]:
        """获取可用于承载力分析的测试数据。"""
        rows = store.rows(self.MODULE)
        return [
            r for r in rows
            if r.get("测试钻孔") == borehole_id and r.get("status") == "已记录"
        ]
