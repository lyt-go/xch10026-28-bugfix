"""数据归档领域服务。

归档有两个独立的事实来源：

* 报告工作台（本模块）登记的是“接件申请/回执”，记录凭哪一次发布依据受理。
* 档案库（``archive_repository``）登记的是真正办成的归档（实归档），以及仅仅
  先收到材料清单的申请（仅接件）。

确认归档时必须回查档案库的真实事实：

* 已有实归档 → 幂等返回，且指向档案库登记的原发布版本，不能用最新版本覆盖。
* 仅有清单 → 不能写成“原版已归档”，必须等实际归档或另行确认；暂挂待更正的原
  接件在正式更正发布新版后才转为实归档。
* 两者都没有 → 按接件冻结的发布版本落一条实归档（原接件按已交付版本完成）。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services import publication
from app.store import store


REPOSITORY_KEY = "data_archive_repository"


def repository_entries() -> list[dict[str, Any]]:
    return store.aux_get(REPOSITORY_KEY, [])


def _archive_status(row: dict[str, Any]) -> str:
    return str(row.get("归档状态") or row.get("status") or "")


class DataArchiveService(BaseModuleService):
    MODULE = "data_archive"
    ENTITY = "归档档案"
    OPERATION_TERM = "确认归档"
    ACTION_HOLD = None
    LIST_FIELDS = ["归档对象", "接件号", "归档类型", "数据量", "发布版本", "归档日期", "保管期限", "归档人", "归档状态", "备注说明"]
    REQUIRED_FIELDS = ["归档对象", "归档类型", "数据量"]
    STATUS_ORDER = ["待归档", "待更正", "已归档", "已备份", "已借阅"]
    ACTION_RULES = {
        "确认归档": "已归档",
        "执行备份": "已备份",
        "借阅登记": "已借阅",
        "暂挂待更正": "待更正",
    }
    NEGATIVE_ACTIONS = []

    # ------------ 接件 ------------

    def _create_entry(self, values: dict[str, Any]):
        report_number = str(values.get("归档对象") or "").strip()
        report = next(
            (r for r in store.rows("survey_report") if r.get("报告编号") == report_number),
            None,
        )
        if report is None:
            return None, [f"cross_ref_parent_not_found_归档对象_{report_number}"]
        if report.get("status") != "已发布":
            return None, [f"cross_constraint_archive_{report_number}_report_not_published"]

        record = publication.publication_for_report(int(report.get("id", 0)))
        if record is None:
            return None, [f"cross_constraint_archive_{report_number}_no_publication_basis"]

        # 更正已登记未复核时，新材料尚未对外生效，新接件不得借用原版材料。
        pending_tests = [
            test_id
            for test_id, version in (record["发布依据"].get("试验版本") or {}).items()
            if _test_pending_revision(test_id)
        ]
        if pending_tests:
            return None, [
                f"cross_constraint_archive_{report_number}_pending_correction_"
                + ",".join(pending_tests)
            ]

        intake_no = str(values.get("接件号") or "").strip() or self._next_intake_no(report_number)

        entry, missing = BaseModuleService._create_entry(
            self,
            {
                **values,
                "接件号": intake_no,
                "发布版本": record.get("发布版本"),
                "归档类型": values.get("归档类型") or "报告数据归档",
                "数据量": values.get("数据量") or str(
                    len(record["发布依据"].get("钻孔", []))
                    + len(record["发布依据"].get("试验", []))
                ),
            },
        )
        if entry is None:
            return entry, missing

        # 接件时冻结“本次受理依据”的版本事实，之后更正只增不改。
        entry["报告id"] = report.get("id")
        entry["发布记录id"] = record.get("id")
        entry["发布版本"] = record.get("发布版本")
        entry["试验版本"] = dict(record["发布依据"].get("试验版本") or {})
        entry["发布钻孔"] = list(record["发布依据"].get("钻孔编号") or [])
        entry["发布试验"] = list(record["发布依据"].get("试验编号") or [])
        entry["接件状态"] = "仅接件"
        entry["归档状态"] = "仅接件"
        entry["实际归档版本"] = None
        return entry, []

    def _next_intake_no(self, report_number: str) -> str:
        existing = [
            r for r in self.rows_for_intake()
            if r.get("归档对象") == report_number
        ]
        return f"ARC-{report_number}-{len(existing) + 1:02d}"

    # ------------ 确认归档 ------------

    def _run_action(
        self,
        entry_id: int,
        action: str,
        remark: str | None = None,
        values: dict[str, Any] | None = None,
    ):
        if action == "确认归档":
            entry = store.find(self.MODULE, entry_id)
            if entry is not None:
                err = self._check_cross_constraint(entry, action, "已归档")
                if err:
                    return None, err
            return self.confirm_archive(entry_id)
        if action == "暂挂待更正":
            return self.hold_for_correction(entry_id)
        return super()._run_action(entry_id, action, remark, values)

    def hold_for_correction(self, entry_id: int):
        """暂挂等正式更正：保留原接件号，不登记为实归档。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if _archive_status(entry) == "已归档":
            return None, "该接件已实际归档，不能改为待更正"
        entry["status"] = "待更正"
        entry["归档状态"] = "待更正"
        entry["接件状态"] = "仅接件"
        entry["pending"] = True
        entry["abnormal"] = False
        return entry, f"接件 {entry.get('接件号')} 已暂挂，保留原接件号等待更正后的新版本"

    def confirm_archive(self, entry_id: int):
        live = store.find(self.MODULE, entry_id)
        if live is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        entry = live

        intake_no = str(entry.get("接件号") or "")
        repo = self._repository_for(intake_no)

        # 1) 档案库已有实归档：幂等回执，指向档案库登记的原发布版本。
        actual = next(
            (r for r in repo if _archive_status(r) in ("实归档", "已归档")), None
        )
        if actual is not None:
            entry["status"] = "已归档"
            entry["归档状态"] = "已归档"
            entry["接件状态"] = "实归档"
            entry["实际归档版本"] = actual.get("发布版本")
            entry["发布版本"] = actual.get("发布版本", entry.get("发布版本"))
            entry["试验版本"] = dict(actual.get("试验版本") or entry.get("试验版本") or {})
            entry["归档日期"] = actual.get("归档日期", entry.get("归档日期"))
            entry["pending"] = False
            entry["abnormal"] = False
            return entry, (
                f"接件 {intake_no} 在档案库已实归档，回执指向原发布版本 "
                f"{actual.get('发布版本')}（未改用后续版本）"
            )

        # 2) 档案库仅收到材料清单、尚无实归档。
        manifest_only = [
            r for r in repo if _archive_status(r) in ("仅接件", "已收件", "清单")
        ]
        if manifest_only:
            report = store.find("survey_report", int(entry.get("报告id", 0) or 0))
            latest = (
                publication.publication_for_report(int(report.get("id", 0)))
                if report
                else None
            )
            # 暂挂的原接件：正式更正已发布新版，按新版实际归档并回填档案库。
            held_ready = (
                _archive_status(entry) == "待更正"
                and latest is not None
                and latest.get("发布版本") != entry.get("发布版本")
            )
            if held_ready:
                version = latest.get("发布版本")
                test_versions = dict(latest["发布依据"].get("试验版本") or {})
                pending = [
                    tid for tid in test_versions if _test_pending_revision(tid)
                ]
                if not pending:
                    self._record_repository(
                        intake_no=intake_no,
                        entry=entry,
                        version=version,
                        test_versions=test_versions,
                        archive_status="实归档",
                    )
                    entry["status"] = "已归档"
                    entry["归档状态"] = "已归档"
                    entry["接件状态"] = "实归档"
                    entry["实际归档版本"] = version
                    entry["发布版本"] = version
                    entry["试验版本"] = test_versions
                    entry["pending"] = False
                    entry["abnormal"] = False
                    return entry, (
                        f"接件 {intake_no} 收到更正后的发布版本 {version}，已实际归档"
                    )
            # 档案库只有清单，报告工作台不能把仅接件写成原版已归档。
            entry["status"] = "待归档" if _archive_status(entry) != "待更正" else "待更正"
            entry["归档状态"] = "仅接件"
            entry["接件状态"] = "仅接件"
            entry["pending"] = True
            return None, (
                f"接件 {intake_no} 仅有材料清单、档案库尚未实际归档，"
                "不能随重试登记为原版已归档；请档案库实际归档后再同步"
            )

        # 3) 无档案库事实：由归档接口按本次实际消费的发布版本落一条实归档。
        frozen = bool(entry.get("发布版本")) and bool(entry.get("试验版本"))
        report = store.find("survey_report", int(entry.get("报告id", 0) or 0))
        if report is None:
            return None, "接件未关联到报告，无法确认归档"
        latest = publication.publication_for_report(int(report.get("id", 0)))
        if latest is None:
            return None, "报告尚无可用的发布依据，无法确认归档"

        if frozen and _archive_status(entry) != "待更正":
            # 已冻结依据的原接件：按已交付版本完成，不因后续更正改换。
            # （更正中新建接件在接件时已被拦截，不会走到这里的冻结分支。）
            version = entry.get("发布版本")
            test_versions = dict(entry.get("试验版本") or {})
        else:
            # 更正中新建或暂挂的接件：使用更正后发布的新版本。
            version = latest.get("发布版本")
            test_versions = dict(latest["发布依据"].get("试验版本") or {})
            pending = [tid for tid in test_versions if _test_pending_revision(tid)]
            if pending:
                entry["status"] = "待更正"
                entry["归档状态"] = "待更正"
                entry["接件状态"] = "仅接件"
                entry["pending"] = True
                return None, (
                    "试验 " + ",".join(pending) + " 更正仍在复核中，"
                    "新接件不得借用待更正材料；请等待复核后发布的新版本"
                )

        self._record_repository(
            intake_no=intake_no,
            entry=entry,
            version=version,
            test_versions=test_versions,
            archive_status="实归档",
        )
        entry["status"] = "已归档"
        entry["归档状态"] = "已归档"
        entry["接件状态"] = "实归档"
        entry["实际归档版本"] = version
        entry["发布版本"] = version
        entry["试验版本"] = test_versions
        entry["归档日期"] = entry.get("归档日期") or "2026-12-03"
        entry["pending"] = False
        entry["abnormal"] = False
        return entry, f"接件 {intake_no} 已按发布版本 {version} 实际归档"

    def _repository_for(self, intake_no: str) -> list[dict[str, Any]]:
        if not intake_no:
            return []
        return [r for r in repository_entries() if r.get("接件号") == intake_no]

    def _record_repository(
        self,
        *,
        intake_no: str,
        entry: dict[str, Any],
        version: Any,
        test_versions: dict[str, Any],
        archive_status: str,
    ) -> dict[str, Any]:
        rows = repository_entries()
        existing = next(
            (r for r in rows if r.get("接件号") == intake_no), None
        )
        if existing is None:
            existing = {
                "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
                "接件号": intake_no,
                "报告编号": entry.get("归档对象"),
                "报告id": entry.get("报告id"),
                "归档日期": "2026-12-03",
            }
            rows.append(existing)
        existing["发布版本"] = version
        existing["试验版本"] = dict(test_versions)
        existing["归档状态"] = archive_status
        store.aux_set(REPOSITORY_KEY, rows)
        return existing

    # ------------ 档案库事实 ------------

    def rows_for_intake(self) -> list[dict[str, Any]]:
        return list(store.rows(self.MODULE))

    def list_repository(self) -> dict[str, Any]:
        """分别列出档案库的实归档与仅接件两种事实。"""
        rows = repository_entries()
        actual = [r for r in rows if _archive_status(r) in ("实归档", "已归档")]
        manifest = [r for r in rows if _archive_status(r) in ("仅接件", "已收件", "清单")]
        return {
            "actual_archives": actual,
            "manifest_only": manifest,
            "all": rows,
        }

    def list_intakes(self) -> list[dict[str, Any]]:
        """报告工作台的接件申请清单（含接件号与冻结的发布依据版本）。"""
        return [
            {
                "id": r.get("id"),
                "接件号": r.get("接件号"),
                "归档对象": r.get("归档对象"),
                "报告id": r.get("报告id"),
                "发布版本": r.get("发布版本"),
                "试验版本": r.get("试验版本"),
                "接件状态": r.get("接件状态"),
                "status": r.get("status"),
            }
            for r in store.rows(self.MODULE)
        ]

    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        """确认归档前需质量审查已通过；释放给正式归档前校验报告已发布。"""
        if action in ("确认归档", "执行备份"):
            archive_target = entry.get("归档对象", "")
            report = next(
                (r for r in store.rows("survey_report") if r.get("报告编号") == archive_target),
                None,
            )
            if report is not None and report.get("status") != "已发布":
                return f"cross_constraint_archive_{archive_target}_report_not_published"
        return None

    def _propagate_status_change(
        self, entry: dict[str, Any], action: str, target: str
    ) -> None:
        """已归档后，将关联的勘察项目状态标记为已结题。"""
        if action in ("确认归档", "执行备份") and target in ("已归档", "已备份"):
            archive_target = entry.get("归档对象", "")
            report_rows = store.rows("survey_report")
            report = next((r for r in report_rows if r.get("报告编号") == archive_target), None)
            if report:
                project_name = report.get("所属项目", "")
                with store.edit("project_register"):
                    proj_rows = store.rows("project_register")
                    for proj in proj_rows:
                        if proj.get("项目名称") == project_name:
                            proj["status"] = "已结题"
                            proj["pending"] = False
                            break

    def get_archive_statistics(self) -> dict[str, Any]:
        """归档数据统计。"""
        rows = store.rows(self.MODULE)
        archived = sum(1 for r in rows if r.get("status") in ("已归档", "已备份"))
        return {
            "total_archives": len(rows),
            "archived": archived,
            "pending": len(rows) - archived,
            "archive_rate_pct": round(archived / len(rows) * 100, 1) if rows else 0,
        }


def _test_pending_revision(test_id: str) -> bool:
    test = next(
        (r for r in store.rows("in_situ_test") if r.get("测试编号") == test_id), None
    )
    if test is None:
        return False
    return publication.effective_test_version(test)["pending_revision"]
