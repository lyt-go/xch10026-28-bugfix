"""发布依据与更正版本：报告发布时冻结本次采用的材料，供发布回执与归档回查。

设计要点（对应 geotech-survey 报告的发布/归档链路）：

* 完备度只按``所属项目``读取本项目自己的材料，绝不把别处的已完成记录当成
  本项目的数据。
* 钻孔只能经``所属项目``归入完备度；试验必须沿``样品 → 钻孔 → 项目``或
  ``钻孔 → 项目``回到同一项目。失去项目归属的旧记录单独注明去向，不参与
  本项目的完备度，也不冒充其它项目的材料。
* 发布时把本次核验采用的钻孔、试验（含更正版本号）写入不可变快照；后续更正
  只产生新版本，不覆盖已发布快照。
* 更正登记（登记后、复核前）不改变已签发报告的交付范围；只有复核通过并发布
  的新版本才可用于新的接件。
"""

from __future__ import annotations

from typing import Any

from app.store import store


PUBLICATIONS_KEY = "survey_report_publications"
CORRECTIONS_KEY = "in_situ_test_corrections"

# 各模块“完成”的业务状态。完备度只认这些状态。
DONE_STATUSES: dict[str, tuple[str, ...]] = {
    "borehole_record": ("已终孔", "已封孔"),
    "stratum_layer": ("已划分", "已复核"),
    "soil_sample": ("已送检", "检测完成"),
    "lab_test": ("已报告",),
    "in_situ_test": ("已记录",),
    "bearing_capacity": ("已提交", "已复核"),
    "quality_check": ("已通过",),
}

CHECK_MODULES: list[tuple[str, str]] = [
    ("borehole_record", "钻孔记录"),
    ("stratum_layer", "地层划分"),
    ("soil_sample", "土样采集"),
    ("lab_test", "室内试验"),
    ("in_situ_test", "原位测试"),
    ("bearing_capacity", "承载力分析"),
    ("quality_check", "质量审查"),
]

# 质量审查只要求本项目有审查记录（其结论由归档前的质量门槛单独把关），
# 与历史行为保持一致；其它模块必须达到完成状态。
REQUIRES_DONE: set[str] = {
    "borehole_record",
    "stratum_layer",
    "soil_sample",
    "lab_test",
    "in_situ_test",
    "bearing_capacity",
}

# 子模块沿哪一列指向钻孔记录。
CHILD_BOREHOLE_FIELD: dict[str, str] = {
    "stratum_layer": "所属钻孔",
    "soil_sample": "取样钻孔",
    "in_situ_test": "测试钻孔",
    "rock_sample": "取样钻孔",
    "groundwater_obs": "钻孔编号",
    "drilling_log": "钻孔编号",
    "seismic_survey": "测线编号",
}


def _norm(value: Any) -> str:
    return str(value or "").strip()


def publications() -> list[dict[str, Any]]:
    return store.aux_get(PUBLICATIONS_KEY, [])


def corrections() -> list[dict[str, Any]]:
    return store.aux_get(CORRECTIONS_KEY, [])


def correction_for(test_id: str) -> dict[str, Any] | None:
    """该试验最新登记/发布的更正记录（供版本判定）。"""
    matched = [c for c in corrections() if _norm(c.get("测试编号")) == _norm(test_id)]
    if not matched:
        return None
    return max(matched, key=lambda c: int(c.get("id", 0)))


def effective_test_version(test: dict[str, Any]) -> dict[str, Any]:
    """返回该试验当前“可对外交付”的版本事实。

    * 未登记更正 → 原版。
    * 更正已登记、未复核 → 仍为原版，但标记 ``pending_revision``（不可用于新接件）。
    * 更正已复核/已发布 → 新版本，``version`` 递增。
    """
    base_version = int(test.get("版本号", 1) or 1)
    correction = correction_for(test.get("测试编号", ""))
    if not correction:
        return {
            "version": base_version,
            "status": "original",
            "pending_revision": False,
            "correction_id": None,
            "结果": test.get("测试结果", ""),
        }
    correction_status = correction.get("status", "")
    if correction_status in ("已复核", "已发布"):
        return {
            "version": int(correction.get("版本号", base_version + 1)),
            "status": "revised",
            "pending_revision": False,
            "correction_id": correction.get("id"),
            "结果": correction.get("更正后结果", test.get("测试结果", "")),
        }
    return {
        "version": base_version,
        "status": "original",
        "pending_revision": True,
        "correction_id": correction.get("id"),
        "结果": test.get("测试结果", ""),
    }


# ---------------------------------------------------------------------------
# 按项目读取材料
# ---------------------------------------------------------------------------

def project_materials(project_name: str) -> dict[str, Any]:
    """只取属于给定项目、并可沿数据链路回到该项目的材料。

    返回 ``owned``（本项目可用记录）与 ``lost``（失去项目归属、单独注明去向
    的旧记录）。
    """
    project = _norm(project_name)
    boreholes = [r for r in store.rows("borehole_record") if _norm(r.get("所属项目")) == project]
    borehole_ids = {_norm(r.get("钻孔编号")) for r in boreholes if _norm(r.get("钻孔编号"))}

    # 样品也必须经本项目钻孔回到项目。
    samples = [
        r for r in store.rows("soil_sample")
        if _norm(r.get("取样钻孔")) in borehole_ids
    ]
    sample_ids = {_norm(r.get("样品编号")) for r in samples if _norm(r.get("样品编号"))}

    owned: dict[str, list[dict[str, Any]]] = {
        "borehole_record": boreholes,
        "stratum_layer": [
            r for r in store.rows("stratum_layer")
            if _norm(r.get("所属钻孔")) in borehole_ids
        ],
        "soil_sample": samples,
        "lab_test": [
            r for r in store.rows("lab_test")
            if _norm(r.get("样品编号")) in sample_ids
        ],
        "in_situ_test": [
            r for r in store.rows("in_situ_test")
            if _norm(r.get("测试钻孔")) in borehole_ids
        ],
        "bearing_capacity": [
            r for r in store.rows("bearing_capacity")
            if any(
                t.get("测试编号") == r.get("分析对象")
                for t in store.rows("in_situ_test")
                if _norm(t.get("测试钻孔")) in borehole_ids
            )
        ],
        # 质量审查以本项目报告编号为审查对象才计入。
        "quality_check": [
            r for r in store.rows("quality_check")
            if _norm(r.get("审查对象"))
            in {
                _norm(rep.get("报告编号"))
                for rep in store.rows("survey_report")
                if _norm(rep.get("所属项目")) == project
            }
        ],
    }

    lost = _lost_records(project, borehole_ids, sample_ids, owned)
    return {"project": project, "owned": owned, "lost": lost}


def _lost_records(
    project: str,
    borehole_ids: set[str],
    sample_ids: set[str],
    owned: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """找出曾经属于本项目、如今无法沿链路回到本项目的旧记录。

    依据本项目历次发布回执里出现过的钻孔/试验编号判断“曾经属于本项目”；
    若现在已追溯不到本项目（钻孔改属或已不存在、试验的钻孔已不可达），则单独
    注明去向，且绝不纳入本项目的完备度。
    """
    history_boreholes: set[str] = set()
    history_tests: set[str] = set()
    project_reports = {
        _norm(r.get("报告编号"))
        for r in store.rows("survey_report")
        if _norm(r.get("所属项目")) == project
    }
    for record in publications():
        if (
            _norm(record.get("所属项目")) != project
            and _norm(record.get("报告编号")) not in project_reports
        ):
            continue
        basis = record.get("发布依据") or {}
        history_boreholes.update(_norm(v) for v in basis.get("钻孔编号", []) if _norm(v))
        history_tests.update(_norm(v) for v in basis.get("试验编号", []) if _norm(v))

    lost: list[dict[str, Any]] = []
    for borehole_no in sorted(history_boreholes):
        if borehole_no in borehole_ids:
            continue
        bh = next(
            (r for r in store.rows("borehole_record") if _norm(r.get("钻孔编号")) == borehole_no),
            None,
        )
        if bh is None:
            lost.append(
                {
                    "module": "borehole_record",
                    "编号": borehole_no,
                    "reason": "发布时的钻孔记录已不存在",
                    "去向": "失去项目归属，未纳入本项目完备度",
                }
            )
        else:
            lost.append(
                {
                    "module": "borehole_record",
                    "编号": borehole_no,
                    "reason": f"钻孔现归属于项目 {bh.get('所属项目')}",
                    "去向": "已改属其它项目，未纳入本项目完备度",
                }
            )

    for test_no in sorted(history_tests):
        test = next(
            (r for r in store.rows("in_situ_test") if _norm(r.get("测试编号")) == test_no),
            None,
        )
        if test is None:
            lost.append(
                {
                    "module": "in_situ_test",
                    "编号": test_no,
                    "reason": "发布时的试验记录已不存在",
                    "去向": "失去项目归属，未纳入本项目完备度",
                }
            )
            continue
        if _norm(test.get("测试钻孔")) not in borehole_ids:
            lost.append(
                {
                    "module": "in_situ_test",
                    "编号": test_no,
                    "reason": "试验所属钻孔已不可追溯到本项目",
                    "去向": "失去项目归属，未纳入本项目完备度",
                }
            )

    return lost


def completeness(project_name: str) -> dict[str, Any]:
    """项目完备度：仅以本项目材料计算，返回缺项与本项目对应记录。"""
    materials = project_materials(project_name)
    owned = materials["owned"]
    module_summary: dict[str, Any] = {}
    missing: list[dict[str, Any]] = []
    incomplete_names: list[str] = []

    for mod_key, mod_name in CHECK_MODULES:
        rows = owned.get(mod_key, [])
        done_statuses = DONE_STATUSES[mod_key]
        done_rows = [r for r in rows if r.get("status") in done_statuses]
        complete = bool(done_rows) if mod_key in REQUIRES_DONE else bool(rows)
        module_summary[mod_key] = {
            "name": mod_name,
            "count": len(rows),
            "done": len(done_rows) if mod_key in REQUIRES_DONE else len(rows),
            "complete": complete,
            "records": rows,
        }
        if not complete:
            incomplete_names.append(mod_name)
            missing.append(
                {
                    "module": mod_key,
                    "module_name": mod_name,
                    "expected_status": list(done_statuses) if mod_key in REQUIRES_DONE else [],
                    "records": [
                        {
                            "id": r.get("id"),
                            "status": r.get("status"),
                            "编号": r.get("钻孔编号")
                            or r.get("层序编号")
                            or r.get("样品编号")
                            or r.get("试验编号")
                            or r.get("测试编号")
                            or r.get("分析对象")
                            or r.get("审查对象"),
                        }
                        for r in rows
                    ],
                }
            )

    return {
        "project": materials["project"],
        "all_complete": not missing,
        "incomplete_modules": incomplete_names,
        "missing": missing,
        "lost": materials["lost"],
        "module_summary": module_summary,
    }


def take_publication_snapshot(project_name: str) -> dict[str, Any]:
    """冻结本次发布的依据：本次完备度采用的各模块材料与试验版本。

    快照与批准发布时的完备度核验来自同一份 ``project_materials``，因此回查时
    能看到与当次核验一致的孔、试验以及其它模块记录。
    """
    materials = project_materials(project_name)
    owned = materials["owned"]
    boreholes = [
        {
            "id": r.get("id"),
            "钻孔编号": r.get("钻孔编号"),
            "status": r.get("status"),
            "版本号": int(r.get("版本号", 1) or 1),
        }
        for r in owned["borehole_record"]
        if r.get("status") in DONE_STATUSES["borehole_record"]
    ]
    tests = []
    for r in owned["in_situ_test"]:
        if r.get("status") not in DONE_STATUSES["in_situ_test"]:
            continue
        version = effective_test_version(r)
        tests.append(
            {
                "id": r.get("id"),
                "测试编号": r.get("测试编号"),
                "测试钻孔": r.get("测试钻孔"),
                "status": r.get("status"),
                "版本号": version["version"],
                "版本状态": version["status"],
                "更正编号": version["correction_id"],
                "测试结果": version["结果"],
            }
        )

    # 本次核验采用的其它模块记录（只收达到完成状态的本项目记录）。
    material_basis: dict[str, list[dict[str, Any]]] = {}
    for mod_key, _name in CHECK_MODULES:
        material_basis[mod_key] = [
            {"id": r.get("id"), "status": r.get("status")}
            | (
                {"测试编号": r.get("测试编号"), "版本号": effective_test_version(r)["version"]}
                if mod_key == "in_situ_test"
                else {}
            )
            for r in owned.get(mod_key, [])
            if r.get("status") in DONE_STATUSES[mod_key]
        ]

    return {
        "项目": materials["project"],
        "钻孔": boreholes,
        "试验": tests,
        "模块依据": material_basis,
        "钻孔编号": [b["钻孔编号"] for b in boreholes],
        "试验编号": [t["测试编号"] for t in tests],
        "试验版本": {t["测试编号"]: t["版本号"] for t in tests},
    }


def record_publication(report: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    """追加一条不可变的发布记录并返回它；版本号随历次发布递增。"""
    existing = publications()
    prior = [
        int(p.get("发布版本", 1) or 1)
        for p in existing
        if int(p.get("报告id", 0)) == int(report.get("id", 0))
        or _norm(p.get("报告编号")) == _norm(report.get("报告编号"))
    ]
    next_version = max(prior, default=0) + 1
    entry = {
        "id": max((int(p.get("id", 0)) for p in existing), default=0) + 1,
        "报告编号": report.get("报告编号"),
        "报告id": report.get("id"),
        "所属项目": report.get("所属项目"),
        "发布版本": next_version,
        "发布依据": snapshot,
        "状态": "已发布",
    }
    existing.append(entry)
    store.aux_set(PUBLICATIONS_KEY, existing)
    return entry


def publication_for_report(report_id: int) -> dict[str, Any] | None:
    matched = [p for p in publications() if int(p.get("报告id", 0)) == int(report_id)]
    if not matched:
        return None
    return max(matched, key=lambda p: int(p.get("id", 0)))


def publication_for_number(report_number: str) -> dict[str, Any] | None:
    matched = [
        p for p in publications() if _norm(p.get("报告编号")) == _norm(report_number)
    ]
    if not matched:
        return None
    return max(matched, key=lambda p: int(p.get("id", 0)))
