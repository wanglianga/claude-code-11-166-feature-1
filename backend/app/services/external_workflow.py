"""Workflow services for external (exchange) credit recognition.

Shared-resolution route (the one expert organisation this platform implements):
  1. College experts maintain source schools / versioned course entries and
     approve ONE shared content resolution per source-version set -> home
     target. The resolution carries no student id and cannot hold personal
     exceptions.
  2. A student submits structured transcript records and recognition requests.
  3. A reviewer verifies the authenticity of THAT student's own evidence, then
     independently approves the per-student recognition (quota-checked).
  4. Approved recognitions enter the home formal pre-audit as synthetic course
     codes carrying only the granted home credits.
  5. Syllabus mislabels / grade corrections freeze the shared basis, locate
     every affected personal recognition, pause new pre-reviews and open
     correction cases; original grades and expert reasons are always preserved.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    AuditLog,
    CorrectionTodo,
    ExternalApplication,
    ExternalCorrectionCase,
    ExternalCorrectionCaseLink,
    ExternalCourseVersion,
    ExternalRecognition,
    ExternalRecognitionRecordUse,
    ExternalRecognitionResolution,
    ExternalResolutionItem,
    ExternalSchool,
    ExternalTranscriptRecord,
    FormalReview,
    User,
)
from .external_rules import (
    check_recognition,
    live_use_for_record,
    live_version_use,
    pseudo_code,
    resolution_item_versions,
)


def _log(db: Session, actor_id: int, action: str, detail: str,
         student_id: int | None = None, day: int = 0) -> None:
    db.add(AuditLog(actor_id=actor_id, action=action, detail=detail,
                    student_id=student_id, day=day))


# --------------------------------------------------------------------------- #
# Source directory & shared content resolutions
# --------------------------------------------------------------------------- #
def create_school(db: Session, actor: User, code: str, name: str) -> ExternalSchool:
    if db.scalars(select(ExternalSchool).where(ExternalSchool.code == code)).first():
        raise ValueError(f"来源校代码 {code} 已存在；同名另一校须用不同代码区分")
    school = ExternalSchool(code=code, name=name)
    db.add(school)
    _log(db, actor.id, "external_school_create", f"登记来源校 {name}（{code}）")
    db.flush()
    return school


def create_course_version(
    db: Session, actor: User, school_code: str, source_course_code: str,
    source_course_name: str, syllabus_version: str, half_credits: int,
) -> ExternalCourseVersion:
    school = db.scalars(
        select(ExternalSchool).where(ExternalSchool.code == school_code)
    ).first()
    if school is None:
        raise ValueError(f"来源校 {school_code} 不存在")
    exists = db.scalars(
        select(ExternalCourseVersion).where(
            ExternalCourseVersion.school_id == school.id,
            ExternalCourseVersion.source_course_code == source_course_code,
            ExternalCourseVersion.syllabus_version == syllabus_version,
        )
    ).first()
    if exists is not None:
        raise ValueError("该来源校课号 + 大纲版本已存在；大纲改版应新建版本行")
    v = ExternalCourseVersion(
        school_id=school.id, source_course_code=source_course_code,
        source_course_name=source_course_name, syllabus_version=syllabus_version,
        half_credits=half_credits,
    )
    db.add(v)
    _log(db, actor.id, "external_version_create",
         f"登记来源课程版本 {school_code}/{source_course_code}@{syllabus_version}"
         f"（{half_credits / 2:g} 学分）")
    db.flush()
    return v


def create_resolution(
    db: Session, actor: User, program_id: int, target_kind: str,
    target_node_code: str | None, target_title: str, granted_half_credits: int,
    required_source_half_credits: int, item_version_ids: list[int],
    expert_note: str | None, day: int,
) -> ExternalRecognitionResolution:
    if target_kind not in ("home_course", "elective_quota"):
        raise ValueError("目标类型必须是 home_course / elective_quota")
    versions = [db.get(ExternalCourseVersion, vid) for vid in item_version_ids]
    if any(v is None for v in versions):
        raise ValueError("包含不存在的来源课程版本")
    schools = {v.school_id for v in versions}
    syl = {v.syllabus_version for v in versions}
    if len(schools) != 1:
        raise ValueError("一个组合内的来源课程必须来自同一所来源校")
    if len(syl) != 1:
        raise ValueError("一个组合内的来源课程必须属于同一大纲版本")
    if any(v.frozen for v in versions):
        raise ValueError("组合包含已冻结的来源版本，不能据此新建内容认定")
    resolution = ExternalRecognitionResolution(
        program_id=program_id, target_kind=target_kind,
        target_node_code=target_node_code, target_title=target_title,
        granted_half_credits=granted_half_credits,
        required_source_half_credits=required_source_half_credits,
        expert_id=actor.id, created_day=day, expert_note=expert_note,
    )
    db.add(resolution)
    db.flush()
    for v in versions:
        db.add(ExternalResolutionItem(
            resolution_id=resolution.id, external_course_version_id=v.id
        ))
    _log(db, actor.id, "external_resolution_create",
         f"通用内容认定 #{resolution.id}：{ '、'.join(v.source_course_code for v in versions) }"
         f" → {target_title}（可认 {granted_half_credits / 2:g} 学分，不含任何个人许可）",
         day=day)
    db.flush()
    return resolution


def revoke_resolution(
    db: Session, actor: User, resolution_id: int, day: int, note: str | None
) -> ExternalRecognitionResolution:
    resolution = db.get(ExternalRecognitionResolution, resolution_id)
    if resolution is None:
        raise ValueError("内容认定决议不存在")
    resolution.status = "revoked"
    resolution.freeze_note = (resolution.freeze_note or "") + f" | 第{day}日撤销：{note or ''}"
    _log(db, actor.id, "external_resolution_revoke",
         f"撤销通用内容认定 #{resolution.id}：{note or ''}；已采用的个人认定保留，新预审暂停",
         day=day)
    db.flush()
    return resolution


# --------------------------------------------------------------------------- #
# Student applications
# --------------------------------------------------------------------------- #
def submit_application(
    db: Session, actor: User, student: User, records_in: list[dict],
    requests_in: list[dict], day: int, note: str | None,
) -> tuple[ExternalApplication, list[str]]:
    if student.program_id is None:
        raise ValueError("该学生尚未绑定培养方案")
    warnings: list[str] = []
    app = ExternalApplication(
        student_id=student.id, program_id=student.program_id,
        status="submitted", submitted_by=actor.id, submitted_day=day, note=note,
    )
    db.add(app)
    db.flush()

    version_to_record: dict[int, ExternalTranscriptRecord] = {}
    for ri in records_in:
        version = db.get(ExternalCourseVersion, ri["external_course_version_id"])
        if version is None:
            raise ValueError("成绩单引用了不存在的来源课程版本")
        if version.frozen:
            warnings.append(
                f"来源版本 {version.source_course_code}@{version.syllabus_version} 已冻结，"
                "新预审暂停"
            )
        rec = ExternalTranscriptRecord(
            application_id=app.id,
            external_course_version_id=version.id,
            term=ri["term"], grade_status=ri["grade_status"],
            original_half_credits=ri["original_half_credits"],
        )
        db.add(rec)
        db.flush()
        version_to_record[version.id] = rec

    # Same source version already occupied in this degree? The new application
    # is accepted as evidence, but its recognition cannot be approved while the
    # earlier live use stands — warn now, hard-block at decision time.
    for vid, rec in version_to_record.items():
        occupied = live_version_use(db, student.id, vid)
        if occupied is not None:
            warnings.append(
                f"来源课版本 #{vid} 的通过事实在本学位已有认定 #{occupied} 占用，"
                "重复申请不能再次使用该额度"
            )

    for rq in requests_in:
        resolution = db.get(ExternalRecognitionResolution, rq["resolution_id"])
        if resolution is None:
            raise ValueError("认定请求引用了不存在的内容认定决议")
        wanted_versions = [
            db.get(ExternalCourseVersion, vid)
            for vid in rq["record_version_ids"]
        ]
        if any(v is None for v in wanted_versions):
            raise ValueError("认定请求引用了未提交的来源课程版本")
        rec = ExternalRecognition(
            application_id=app.id, student_id=student.id,
            program_id=student.program_id, resolution_id=resolution.id,
            target_kind=resolution.target_kind,
            target_node_code=resolution.target_node_code,
            target_title=resolution.target_title,
            granted_half_credits=resolution.granted_half_credits,
            status="pending",
        )
        db.add(rec)
        db.flush()
        for v in wanted_versions:
            # Pending recognitions do NOT occupy quota yet: the use is released
            # until the per-student approval claims it, so two reviewers
            # contending for the same source fact each get a pending item and
            # the first successful approval wins the single live use.
            db.add(ExternalRecognitionRecordUse(
                recognition_id=rec.id,
                transcript_record_id=version_to_record[v.id].id,
                released=True,
            ))
    _log(db, actor.id, "external_application_submit",
         f"学生提交校外成绩认定申请 #{app.id}（{len(records_in)} 条来源成绩，"
         f"{len(requests_in)} 项认定请求）", student.id, day)
    db.flush()
    return app, warnings


def verify_authenticity(
    db: Session, actor: User, record_id: int, verified: bool,
    day: int, note: str | None,
) -> ExternalTranscriptRecord:
    rec = db.get(ExternalTranscriptRecord, record_id)
    if rec is None:
        raise ValueError("来源成绩记录不存在")
    if rec.voided:
        raise ValueError("该记录已失效（来源更正），请对更正后的新记录核实")
    rec.authenticity_status = "verified" if verified else "disputed"
    rec.authenticity_by = actor.id
    rec.authenticity_day = day
    rec.authenticity_note = note
    app = db.get(ExternalApplication, rec.application_id)
    if app.status == "submitted":
        app.status = "under_review"
    _log(db, actor.id, "external_authenticity",
         f"对学生 #{app.student_id} 记录 #{record_id} 真实性核实："
         f"{'通过' if verified else '存疑'}（{note or ''}）", app.student_id, day)
    db.flush()
    return rec


def decide_recognition(
    db: Session, actor: User, recognition_id: int, approve: bool,
    day: int, note: str | None,
) -> tuple[ExternalRecognition, list[str]]:
    rec = db.get(ExternalRecognition, recognition_id)
    if rec is None:
        raise ValueError("认定事项不存在")
    if rec.status in ("voided", "corrected"):
        return rec, [f"认定已处于终态 {rec.status}，不能再决定"]
    app = db.get(ExternalApplication, rec.application_id)
    if not approve:
        rec.status = "rejected"
        rec.reviewer_id = actor.id
        rec.reviewed_day = day
        rec.review_note = note
        _release_uses(db, rec.id)
        _log(db, actor.id, "external_recognition_reject",
             f"驳回学生 #{rec.student_id} 认定 #{rec.id}：{note or ''}",
             rec.student_id, day)
        db.flush()
        return rec, []

    check = check_recognition(db, rec)
    if not check.ok:
        # Half-complete groups / missing evidence move to waiting_material,
        # never to an approval.
        rec.status = "waiting_material"
        rec.reviewer_id = actor.id
        rec.reviewed_day = day
        rec.review_note = "；".join(check.problems)
        app.status = "waiting_material"
        _log(db, actor.id, "external_recognition_waiting",
             f"学生 #{rec.student_id} 认定 #{rec.id} 待补材料："
             + "；".join(check.problems), rec.student_id, day)
        db.flush()
        return rec, check.problems

    rec.status = "approved"
    rec.reviewer_id = actor.id
    rec.reviewed_day = day
    rec.review_note = note or "三层审查通过：内容等价（通用决议）、本人有效通过且真实性已核实、额度未重复"
    # Claim the quota: this recognition's source-fact uses become the single
    # live use; a competing pending recognition will now fail the same check.
    for use in db.scalars(
        select(ExternalRecognitionRecordUse).where(
            ExternalRecognitionRecordUse.recognition_id == rec.id
        )
    ).all():
        use.released = False
    app.status = "approved"
    app.decided_by = actor.id
    app.decided_day = day
    _log(db, actor.id, "external_recognition_approve",
         f"批准学生 #{rec.student_id} 认定 #{rec.id} → {rec.target_title}"
         f"（仅 {rec.granted_half_credits / 2:g} 本校学分，{pseudo_code(rec.id)}）",
         rec.student_id, day)
    db.flush()
    return rec, []


def _release_uses(db: Session, recognition_id: int) -> None:
    uses = db.scalars(
        select(ExternalRecognitionRecordUse).where(
            ExternalRecognitionRecordUse.recognition_id == recognition_id
        )
    ).all()
    for use in uses:
        use.released = True


def withdraw_application(
    db: Session, actor: User, application_id: int, day: int, note: str | None
) -> tuple[ExternalApplication | None, list[str]]:
    app = db.get(ExternalApplication, application_id)
    if app is None:
        return None, ["校外认定申请不存在"]
    adopted = [r for r in app.recognitions if r.formally_adopted]
    if adopted:
        return app, [
            "该申请已有认定计入正式预审，不能直接撤回删除；"
            "须按来源更正流程办理更正案件，原文件与原专家理由保留"
        ]
    for rec in app.recognitions:
        _release_uses(db, rec.id)
        if rec.status not in ("rejected",):
            rec.status = "voided"
            rec.review_note = (rec.review_note or "") + f" | 第{day}日学生撤回，额度释放"
    app.status = "withdrawn"
    app.note = (app.note or "") + f" | 第{day}日撤回：{note or ''}"
    _log(db, actor.id, "external_application_withdraw",
         f"学生 #{app.student_id} 撤回申请 #{app.id}，未采用，认定占用已释放",
         app.student_id, day)
    db.flush()
    return app, []


# --------------------------------------------------------------------------- #
# Source-side corrections: syllabus mislabel & grade correction
# --------------------------------------------------------------------------- #
def _resolutions_using_version(db: Session, version_id: int) -> list[ExternalRecognitionResolution]:
    items = db.scalars(
        select(ExternalResolutionItem).where(
            ExternalResolutionItem.external_course_version_id == version_id
        )
    ).all()
    return [db.get(ExternalRecognitionResolution, i.resolution_id) for i in items]


def _recognitions_under_resolutions(
    db: Session, resolution_ids: list[int]
) -> list[ExternalRecognition]:
    if not resolution_ids:
        return []
    return list(db.scalars(
        select(ExternalRecognition).where(
            ExternalRecognition.resolution_id.in_(resolution_ids),
            ExternalRecognition.status.in_(["approved", "corrected", "waiting_material", "pending"]),
        )
    ).all())


def _open_correction_case(
    db: Session, actor: User, kind: str, school_code: str,
    source_course_code: str, syllabus_version: str, detail: str,
    recognition: ExternalRecognition, day: int,
) -> ExternalCorrectionCase:
    case = ExternalCorrectionCase(
        kind=kind, affected_school_code=school_code,
        affected_source_course_code=source_course_code,
        affected_syllabus_version=syllabus_version,
        detail=f"{detail}；影响学生 #{recognition.student_id} 认定 #{recognition.id}",
        created_day=day, created_by=actor.id,
    )
    db.add(case)
    db.flush()
    # Keep every case link; the scalar pointer records the latest case.
    db.add(ExternalCorrectionCaseLink(
        case_id=case.id, recognition_id=recognition.id
    ))
    recognition.correction_case_id = case.id
    app = db.get(ExternalApplication, recognition.application_id)
    if app.status in ("approved", "under_review", "submitted", "waiting_material"):
        app.status = "correction_pending"
    if recognition.formally_adopted and recognition.formal_review_id is not None:
        rv = db.get(FormalReview, recognition.formal_review_id)
        if rv is not None and rv.status == "confirmed":
            rv.status = "issued_basis_void"
            rv.basis_voided_day = day
        db.add(CorrectionTodo(
            student_id=recognition.student_id, review_id=recognition.formal_review_id,
            kind=f"external_{kind}",
            detail=f"已发正式预审保留原分配；{detail}，校外认定 #{recognition.id} 须更正",
            created_day=day,
        ))
    _log(db, actor.id, "external_correction_case",
         f"开立更正案件 #{case.id}（{kind}）：{detail}，学生 #{recognition.student_id}",
         recognition.student_id, day)
    return case


def freeze_course_version(
    db: Session, actor: User, version_id: int, day: int, note: str,
) -> dict:
    """Source confirms the syllabus version was mislabelled. Freeze the
    version and every resolution combining it; locate all personal
    recognitions and open correction cases. Same-named courses at other
    schools are untouched because identity is school code + version."""
    version = db.get(ExternalCourseVersion, version_id)
    if version is None:
        raise ValueError("来源课程版本不存在")
    school = db.get(ExternalSchool, version.school_id)
    version.frozen = True
    version.freeze_note = note
    resolutions = _resolutions_using_version(db, version_id)
    affected_recognitions: list[ExternalRecognition] = []
    cases: list[ExternalCorrectionCase] = []
    for resolution in resolutions:
        if resolution.status == "active":
            resolution.status = "frozen"
            resolution.frozen_day = day
            resolution.freeze_note = note
    db.flush()
    for resolution in resolutions:
        for rec in _recognitions_under_resolutions(db, [resolution.id]):
            affected_recognitions.append(rec)
            case = _open_correction_case(
                db, actor, "syllabus_mislabel", school.code,
                version.source_course_code, version.syllabus_version,
                f"来源确认 {school.code}/{version.source_course_code}@"
                f"{version.syllabus_version} 大纲版本标错：{note}",
                rec, day,
            )
            cases.append(case)
    _log(db, actor.id, "external_version_freeze",
         f"冻结来源版本 {school.code}/{version.source_course_code}@"
         f"{version.syllabus_version}；暂停 {len(resolutions)} 条通用决议、"
         f"定位 {len(affected_recognitions)} 条个人认定；同名他校不受影响", day=day)
    db.flush()
    return {
        "version_id": version_id,
        "frozen_resolution_ids": [r.id for r in resolutions],
        "affected_recognition_ids": [r.id for r in affected_recognitions],
        "correction_case_ids": [c.id for c in cases],
    }


def correct_external_grade(
    db: Session, actor: User, record_id: int, new_status: str,
    day: int, note: str | None,
) -> tuple[ExternalTranscriptRecord, list[ExternalCorrectionCase]]:
    """Correct one student's source grade. The original row is retained and
    voided; a fresh row carries the corrected status and must be re-verified.
    Recognitions relying on the old fact get correction cases."""
    if new_status not in ("passed", "failed", "in_progress", "unknown"):
        raise ValueError("非法成绩状态")
    old = db.get(ExternalTranscriptRecord, record_id)
    if old is None:
        raise ValueError("来源成绩记录不存在")
    old_status = old.grade_status
    old.voided = True
    old.void_note = f"第{day}日来源成绩更正：{old_status}→{new_status}（{note or ''}），原记录保留"
    new_rec = ExternalTranscriptRecord(
        application_id=old.application_id,
        external_course_version_id=old.external_course_version_id,
        term=old.term, grade_status=new_status,
        original_half_credits=old.original_half_credits,
        authenticity_status="unverified",
    )
    db.add(new_rec)
    db.flush()
    version = db.get(ExternalCourseVersion, old.external_course_version_id)
    school = db.get(ExternalSchool, version.school_id)
    uses = db.scalars(
        select(ExternalRecognitionRecordUse).where(
            ExternalRecognitionRecordUse.transcript_record_id == old.id,
            ExternalRecognitionRecordUse.released.is_(False),
        )
    ).all()
    cases = []
    for use in uses:
        recognition = db.get(ExternalRecognition, use.recognition_id)
        if recognition is None:
            continue
        case = _open_correction_case(
            db, actor, "grade_correction", school.code,
            version.source_course_code, version.syllabus_version,
            f"学生 #{recognition.student_id} 的 {version.source_course_code} "
            f"成绩更正 {old_status}→{new_status}（{note or ''}）",
            recognition, day,
        )
        cases.append(case)
    _log(db, actor.id, "external_grade_correction",
         f"学生来源成绩记录 #{record_id} 更正 {old_status}→{new_status}，"
         "原记录与原专家理由保留，新记录待真实性复核", day=day)
    db.flush()
    return new_rec, cases


def resolve_correction_case(
    db: Session, actor: User, case_id: int, uphold: bool,
    day: int, note: str | None,
) -> ExternalCorrectionCase:
    case = db.get(ExternalCorrectionCase, case_id)
    if case is None:
        raise ValueError("更正案件不存在")
    if case.status == "resolved":
        raise ValueError("更正案件已处理")
    links = db.scalars(
        select(ExternalCorrectionCaseLink).where(
            ExternalCorrectionCaseLink.case_id == case.id
        )
    ).all()
    recognitions = [
        db.get(ExternalRecognition, link.recognition_id) for link in links
    ]
    case.status = "resolved"
    case.resolved_day = day
    case.resolved_note = note
    for rec in recognitions:
        app = db.get(ExternalApplication, rec.application_id)
        if uphold:
            # Basis re-established (e.g. new syllabus version / corrected pass
            # re-verified via a fresh resolution and record).
            rec.status = "corrected"
            rec.review_note = (rec.review_note or "") + f" | 第{day}日更正维持：{note or ''}"
            if app.status == "correction_pending":
                app.status = "corrected"
        else:
            rec.status = "voided"
            rec.review_note = (rec.review_note or "") + f" | 第{day}日更正不成立，认定作废：{note or ''}"
            _release_uses(db, rec.id)
            if app.status == "correction_pending":
                app.status = "corrected"
    _log(db, actor.id, "external_correction_resolve",
         f"更正案件 #{case.id} 处理：{'维持（须按新依据重办）' if uphold else '认定作废、额度释放'}：{note or ''}",
         day=day)
    db.flush()
    return case


# --------------------------------------------------------------------------- #
# Formal adoption
# --------------------------------------------------------------------------- #
def mark_formally_adopted(
    db: Session, review_id: int, recognition_ids: list[int], day: int
) -> None:
    # A new whole allocation supersedes the previous one within this degree:
    # reset every recognition of the affected students first, then adopt only
    # the recognitions chosen in this review.
    if not recognition_ids:
        return
    target_students = {
        db.get(ExternalRecognition, rid).student_id
        for rid in recognition_ids
        if db.get(ExternalRecognition, rid) is not None
    }
    all_recs = db.scalars(
        select(ExternalRecognition).where(
            ExternalRecognition.student_id.in_(target_students)
        )
    ).all()
    chosen = set(recognition_ids)
    for rec in all_recs:
        if rec.id in chosen:
            rec.formally_adopted = True
            rec.formal_review_id = review_id
        elif rec.formally_adopted:
            rec.formally_adopted = False
            rec.formal_review_id = None
