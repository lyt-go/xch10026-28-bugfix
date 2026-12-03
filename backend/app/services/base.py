"""模块服务基类：共享查询、登记、动作、统计和跨模块引用骨架。

跨模块链路约束（geotech-survey v2）：
  project_register → borehole_record → stratum_layer → soil_sample → lab_test
  in_situ_test → borehole_record → bearing_capacity → survey_report
  stratum_layer → profile_section → parameter_stat
  equipment_calib → in_situ_test/lab_test/drilling_log
  quality_check → 各模块 → data_archive
"""
from __future__ import annotations

from typing import Any

from app.store import store


# ---------------------------------------------------------------------------
# 跨模块引用映射表
# ---------------------------------------------------------------------------
CROSS_REF_MAP: dict[str, dict[str, Any]] = {
    "borehole_record": {
        "parent": "project_register",
        "parent_label": "所属项目",
        "parent_field": "项目名称",
        "child_key": "钻孔编号",
    },
    "stratum_layer": {
        "parent": "borehole_record",
        "parent_label": "所属钻孔",
        "parent_field": "钻孔编号",
        "child_key": "层序编号",
    },
    "soil_sample": {
        "parent": "borehole_record",
        "parent_label": "取样钻孔",
        "parent_field": "钻孔编号",
        "child_key": "样品编号",
    },
    "lab_test": {
        "parent": "soil_sample",
        "parent_label": "样品编号",
        "parent_field": "样品编号",
        "child_key": "试验编号",
    },
    "in_situ_test": {
        "parent": "borehole_record",
        "parent_label": "测试钻孔",
        "parent_field": "钻孔编号",
        "child_key": "测试编号",
    },
    "bearing_capacity": {
        "parent": "in_situ_test",
        "parent_label": "分析对象",
        "parent_field": "测试编号",
        "child_key": "分析对象",
    },
    "survey_report": {
        "parent": "project_register",
        "parent_label": "所属项目",
        "parent_field": "项目名称",
        "child_key": "报告编号",
    },
    "profile_section": {
        "parent": "stratum_layer",
        "parent_label": "所属项目",
        "parent_field": "层序编号",
        "child_key": "剖面编号",
    },
    "parameter_stat": {
        "parent": "stratum_layer",
        "parent_label": "统计范围",
        "parent_field": "层序编号",
        "child_key": "参数名称",
    },
    "rock_sample": {
        "parent": "borehole_record",
        "parent_label": "取样钻孔",
        "parent_field": "钻孔编号",
        "child_key": "岩样编号",
    },
    "groundwater_obs": {
        "parent": "borehole_record",
        "parent_label": "钻孔编号",
        "parent_field": "钻孔编号",
        "child_key": "钻孔编号",
    },
    "drilling_log": {
        "parent": "borehole_record",
        "parent_label": "钻孔编号",
        "parent_field": "钻孔编号",
        "child_key": "钻孔编号",
    },
    "survey_point": {
        "parent": "project_register",
        "parent_label": "所属项目",
        "parent_field": "项目名称",
        "child_key": "测点编号",
    },
    "quality_check": {
        "parent": "survey_report",
        "parent_label": "审查对象",
        "parent_field": "报告编号",
        "child_key": "审查对象",
    },
    "data_archive": {
        "parent": "survey_report",
        "parent_label": "归档对象",
        "parent_field": "报告编号",
        "child_key": "归档对象",
    },
    "equipment_calib": {
        "parent": None,
        "parent_label": None,
        "parent_field": "仪器编号",
        "child_key": "仪器编号",
    },
    "seismic_survey": {
        "parent": "borehole_record",
        "parent_label": "测线编号",
        "parent_field": "钻孔编号",
        "child_key": "测线编号",
    },
}


# ---------------------------------------------------------------------------
# 设备与模块的关联约束
# ---------------------------------------------------------------------------
EQUIPMENT_MODULES: dict[str, list[str]] = {
    "in_situ_test": ["equipment_calib"],
    "lab_test": ["equipment_calib"],
    "drilling_log": ["equipment_calib"],
}


class BaseModuleService:
    MODULE = ""
    ENTITY = ""
    LIST_FIELDS: list[str] = []
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER: list[str] = []
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []
    ACTION_HOLD = None

    # ------------ 基础 CRUD ------------

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(store.rows(self.MODULE))
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword and self.LIST_FIELDS:
            field = self.LIST_FIELDS[0]
            rows = [row for row in rows if keyword.casefold() in str(row.get(field, "")).casefold()]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        return store.find(self.MODULE, entry_id)

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        with store.edit(self.MODULE):
            return self._create_entry(values)

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, ["register_missing_" + field for field in missing]

        # 跨模块引用验证：新增记录时父模块引用须存在
        ref_err = self._validate_parent_reference(values)
        if ref_err:
            return None, [ref_err]

        # 设备校验：若当前模块依赖设备标定状态
        equip_err = self._validate_equipment_status(values)
        if equip_err:
            return None, [equip_err]

        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    def run_action(
        self,
        entry_id: int,
        action: str,
        remark: str | None = None,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._run_action(entry_id, action, remark, values or {})

    def _run_action(
        self,
        entry_id: int,
        action: str,
        remark: str | None = None,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        # 跨模块操作前约束检查
        constraint_err = self._check_cross_constraint(entry, action, target)
        if constraint_err:
            return None, constraint_err

        hold = self.ACTION_HOLD
        if hold and action == hold["action"]:
            field = hold["match_field"]
            if not entry.get(field):
                return None, f"缺少{field}，无法核验"
            if any(
                row.get(field) == entry[field] and row["status"] == hold["source_status"]
                for row in store.rows(hold["source"])
            ):
                return None, hold["message"]

        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS

        # 动作后副作用：联动上一级模块状态
        self._propagate_status_change(entry, action, target)

        return entry, f"{self.ENTITY}已{action}"

    # ------------ 跨模块引用验证 ------------

    def _validate_parent_reference(self, values: dict[str, Any]) -> str | None:
        """验证新记录的父模块引用是否存在且未异常。"""
        ref = CROSS_REF_MAP.get(self.MODULE)
        if not ref or not ref.get("parent"):
            return None
        parent_module = ref["parent"]
        parent_label = ref["parent_label"]
        parent_field = ref["parent_field"]
        parent_value = values.get(parent_label)
        if not parent_value:
            return f"cross_ref_missing_parent_{parent_label}"
        parent_rows = store.rows(parent_module)
        matched = [
            r for r in parent_rows
            if str(r.get(parent_field, "")) == str(parent_value)
        ]
        if not matched:
            return f"cross_ref_parent_not_found_{parent_label}_{parent_value}"
        # 父模块若异常，禁止新增
        if any(r.get("abnormal") for r in matched):
            return f"cross_ref_parent_abnormal_{parent_label}_{parent_value}"
        return None

    def _validate_equipment_status(self, values: dict[str, Any]) -> str | None:
        """检查关联设备标定是否有效（至少有一台已标定且无异常的仪器）。"""
        equip_modules = EQUIPMENT_MODULES.get(self.MODULE, [])
        if not equip_modules:
            return None
        for eq_module in equip_modules:
            equip_rows = store.rows(eq_module)
            if not equip_rows:
                continue
            if not any(
                not eq_row.get("abnormal") and eq_row.get("status") == "已标定"
                for eq_row in equip_rows
            ):
                failed = next(
                    (r for r in equip_rows if r.get("abnormal") or r.get("status") == "不合格"),
                    equip_rows[0],
                )
                return f"equip_calib_failed_{failed.get('仪器编号', 'unknown')}"
        return None

    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        """操作前跨模块约束检查。

        各子类应覆盖此方法实现领域特定约束。
        例如：borehole_record 终孔前地层须已划分；lab_test 开始试验前样品须已送检。
        """
        return None

    def _propagate_status_change(
        self, entry: dict[str, Any], action: str, target: str
    ) -> None:
        """动作完成后级联更新关联模块状态。"""
        pass

    # ------------ 跨模块查询 ------------

    def query_children(self, entry: dict[str, Any]) -> list[dict[str, list[dict[str, Any]]]]:
        """查询当前记录的直系子记录（向下游模块查找）。"""
        results: list[dict[str, list[dict[str, Any]]]] = []
        child_key = CROSS_REF_MAP.get(self.MODULE, {}).get("child_key")
        if not child_key:
            return results
        parent_value = entry.get(child_key)
        if not parent_value:
            return results
        for mod_key, ref in CROSS_REF_MAP.items():
            if ref.get("parent") != self.MODULE:
                continue
            match_field = ref.get("parent_label")
            if not match_field:
                continue
            child_rows = store.rows(mod_key)
            matched = [
                r for r in child_rows
                if str(r.get(match_field, "")) == str(parent_value)
            ]
            if matched:
                results.append({mod_key: matched})
        return results

    def query_parent(self, entry: dict[str, Any]) -> dict[str, Any] | None:
        """查询当前记录的上游父记录。"""
        ref = CROSS_REF_MAP.get(self.MODULE)
        if not ref or not ref.get("parent"):
            return None
        parent_module = ref["parent"]
        parent_label = ref.get("parent_label")
        parent_field = ref.get("parent_field")
        if not parent_label or not parent_field:
            return None
        parent_value = entry.get(parent_label)
        if not parent_value:
            return None
        parent_rows = store.rows(parent_module)
        for r in parent_rows:
            if str(r.get(parent_field, "")) == str(parent_value):
                return r
        return None

    def validate_full_chain(self, entry: dict[str, Any]) -> dict[str, Any]:
        """沿数据链路向上追溯，验证整条链路的完整性。

        返回: {"valid": bool, "chain": [模块列表], "broken_at": 断裂位置或None}
        """
        chain: list[dict[str, Any]] = []
        current_row = entry
        current_module = self.MODULE
        chain.append({"module": current_module, "entry": current_row})
        while True:
            ref = CROSS_REF_MAP.get(current_module)
            if not ref or not ref.get("parent"):
                break
            parent_module = ref["parent"]
            parent_label = ref.get("parent_label")
            parent_field = ref.get("parent_field")
            if not parent_label:
                break
            parent_value = current_row.get(parent_label)
            if not parent_value:
                return {"valid": False, "chain": chain, "chain_depth": len(chain), "broken_at": current_module}
            parent_rows = store.rows(parent_module)
            found = None
            for r in parent_rows:
                if str(r.get(parent_field, "")) == str(parent_value):
                    found = r
                    break
            if not found:
                return {"valid": False, "chain": chain, "chain_depth": len(chain), "broken_at": f"{parent_module}/{parent_label}={parent_value}"}
            chain.append({"module": parent_module, "entry": found})
            current_row = found
            current_module = parent_module
        return {"valid": True, "chain": chain, "chain_depth": len(chain), "broken_at": None}

    # ------------ 状态统计 ------------

    def domain_snapshot(self) -> dict[str, Any]:
        """返回本模块的状态统计与业务对象，供其他模块读取。"""
        rows = store.rows(self.MODULE)
        by_status = {
            status: sum(1 for row in rows if row.get("status") == status)
            for status in self.STATUS_ORDER
        }
        ref = CROSS_REF_MAP.get(self.MODULE, {})
        return {
            "module": self.MODULE,
            "entity": self.ENTITY,
            "artifact": f"{self.ENTITY}状态记录",
            "count": len(rows),
            "by_status": by_status,
            "abnormal": sum(1 for row in rows if row.get("abnormal")),
            "parent_module": ref.get("parent"),
            "child_key": ref.get("child_key"),
        }

    def cross_chain_summary(
        self, entry_id: int | None = None
    ) -> dict[str, Any]:
        """生成跨模块链路摘要，供 report/quality_check 汇总。

        沿 project → borehole → stratum → sample → lab_test 纵向链路，
        以及 in_situ_test → bearing_capacity，stratum → profile → param_stat 横向收集。
        """
        rows = store.rows(self.MODULE)
        entry = next((r for r in rows if r["id"] == entry_id), None) if entry_id else (rows[0] if rows else None)
        chain_result = self.validate_full_chain(entry) if entry else {"valid": False, "chain": [], "broken_at": "no_entry"}

        children = self.query_children(entry) if entry else []

        # 统计关联钻孔和地层
        related_modules: dict[str, int] = {}
        for mod_key in store.module_names():
            if mod_key == self.MODULE:
                continue
            mod_rows = store.rows(mod_key)
            if mod_rows:
                related_modules[mod_key] = len(mod_rows)

        return {
            "module": self.MODULE,
            "entry_sample": entry,
            "chain_valid": chain_result["valid"],
            "chain_depth": len(chain_result["chain"]),
            "broken_at": chain_result["broken_at"],
            "children_count": len(children),
            "children_summary": {list(c.keys())[0]: len(list(c.values())[0]) for c in children if c},
            "related_module_sizes": related_modules,
        }