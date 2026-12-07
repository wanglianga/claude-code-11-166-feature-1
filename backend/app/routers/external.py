"""Routes for external (exchange) credit recognition.

Role split:
  - college_admin: source schools / versioned entries, shared content
    resolutions, syllabus freezes, grade corrections, correction-case handling;
  - requirement_reviewer: per-student authenticity checks and the independent
    per-student recognition decision (the shared resolution never decides for
    a person);
  - student / counselor: submit and withdraw their own applications, read
    their own materials and recognition trace.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import current_user, require_roles
from ..database import get_db
from ..models import (
    ExternalApplication,
    ExternalCorrectionCase,
    ExternalCorrectionCaseLink,
    ExternalCourseVersion,
    ExternalRecognition,
    ExternalRecognitionResolution,
    ExternalSchool,
    ExternalTranscriptRecord,
    RequirementNode,
    User,
)
from ..schemas_external import (
    ApplicationIn,
    ApplicationWithdrawIn,
    AuthenticityIn,
    CorrectionResolveIn,
    CourseVersionIn,
    ExternalGradeCorrectIn,
    RecognitionDecisionIn,
    ResolutionFreezeIn,
    ResolutionIn,
    SchoolIn,
    VersionFreezeIn,
)
from ..services import external_workflow as ew
from ..services.external_rules import (
    application_detail,
    recognition_detail,
    resolution_item_versions,
    traceability_rows,
    version_out,
    workload_stats,
)

router = APIRouter(prefix="/api/external", tags=["external"])


# --------------------------------------------------------------------------- #
# Source directory (college admin)
# --------------------------------------------------------------------------- #
@router.get("/schools")
def list_schools(db: Session = Depends(get_db), _: User = Depends(current_user)):
    rows = db.scalars(select(ExternalSchool).order_by(ExternalSchool.code)).all()
    return [{"id": s.id, "code": s.code, "name": s.name} for s in rows]


@router.post("/schools")
def post_school(body: SchoolIn, db: Session = Depends(get_db),
                actor: User = Depends(require_roles("college_admin"))):
    try:
        school = ew.create_school(db, actor, body.code, body.name)
        db.commit()
        db.refresh(school)
        return {"id": school.id, "code": school.code, "name": school.name}
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e))


@router.get("/course-versions")
def list_versions(school_code: str | None = None, db: Session = Depends(get_db),
                  _: User = Depends(current_user)):
    stmt = select(ExternalCourseVersion).order_by(
        ExternalCourseVersion.id
    )
    rows = list(db.scalars(stmt).all())
    out = [version_out(db, v) for v in rows]
    if school_code:
        out = [v for v in out if v["school_code"] == school_code]
    return out


@router.post("/course-versions")
def post_version(body: CourseVersionIn, db: Session = Depends(get_db),
                 actor: User = Depends(require_roles("college_admin"))):
    try:
        v = ew.create_course_version(
            db, actor, body.school_code, body.source_course_code,
            body.source_course_name, body.syllabus_version, body.half_credits,
        )
        db.commit()
        db.refresh(v)
        return version_out(db, v)
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e))


# --------------------------------------------------------------------------- #
# Shared content resolutions (experts, layer 1)
# --------------------------------------------------------------------------- #
@router.get("/resolutions")
def list_resolutions(db: Session = Depends(get_db),
                     _: User = Depends(current_user)):
    rows = db.scalars(
        select(ExternalRecognitionResolution).order_by(ExternalRecognitionResolution.id)
    ).all()
    return [{
        "id": r.id,
        "program_id": r.program_id,
        "target_kind": r.target_kind,
        "target_node_code": r.target_node_code,
        "target_title": r.target_title,
        "granted_half_credits": r.granted_half_credits,
        "required_source_half_credits": r.required_source_half_credits,
        "status": r.status,
        "expert_id": r.expert_id,
        "created_day": r.created_day,
        "frozen_day": r.frozen_day,
        "freeze_note": r.freeze_note,
        "expert_note": r.expert_note,
        "items": [version_out(db, v) for v in resolution_item_versions(db, r.id)],
    } for r in rows]


@router.post("/resolutions")
def post_resolution(body: ResolutionIn, db: Session = Depends(get_db),
                    actor: User = Depends(require_roles("college_admin",
                                                        "requirement_reviewer"))):
    if body.target_kind == "home_course" and not body.target_node_code:
        raise HTTPException(400, "认成具体本校课程须指定目标要求叶子")
    program_id = _first_program_id(db)
    try:
        r = ew.create_resolution(
            db, actor, program_id, body.target_kind, body.target_node_code,
            body.target_title, body.granted_half_credits,
            body.required_source_half_credits, body.item_version_ids,
            body.expert_note, body.day,
        )
        db.commit()
        db.refresh(r)
        return {"id": r.id, "status": r.status}
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e))


@router.post("/resolutions/freeze")
def freeze_resolution(body: ResolutionFreezeIn, db: Session = Depends(get_db),
                      actor: User = Depends(require_roles("college_admin"))):
    try:
        r = ew.revoke_resolution(
            db, actor, body.resolution_id, body.day, body.note
        )
        db.commit()
        return {"id": r.id, "status": r.status}
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e))


def _first_program_id(db: Session) -> int:
    from ..models import Program
    prog = db.scalars(select(Program).order_by(Program.id)).first()
    if prog is None:
        raise HTTPException(400, "尚无培养方案")
    return prog.id


# --------------------------------------------------------------------------- #
# Student applications & transcript records
# --------------------------------------------------------------------------- #
@router.post("/applications")
def post_application(body: ApplicationIn, db: Session = Depends(get_db),
                     actor: User = Depends(require_roles("student", "counselor"))):
    student = db.get(User, body.student_id)
    if student is None or student.role != "student":
        raise HTTPException(404, "学生不存在")
    if actor.role == "student" and actor.id != student.id:
        raise HTTPException(403, "学生只能提交本人的校外认定申请")
    try:
        app, warnings = ew.submit_application(
            db, actor, student,
            [r.model_dump() for r in body.records],
            [r.model_dump() for r in body.requests],
            body.day, body.note,
        )
        db.commit()
        return {"application_id": app.id, "warnings": warnings}
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e))


@router.get("/applications")
def list_applications(student_id: int | None = None, db: Session = Depends(get_db),
                      actor: User = Depends(current_user)):
    stmt = select(ExternalApplication).order_by(ExternalApplication.id.desc())
    if actor.role == "student":
        stmt = stmt.where(ExternalApplication.student_id == actor.id)
    elif student_id is not None:
        stmt = stmt.where(ExternalApplication.student_id == student_id)
    apps = db.scalars(stmt).all()
    return [application_detail(db, a) for a in apps]


@router.get("/applications/{application_id}")
def get_application(application_id: int, db: Session = Depends(get_db),
                    actor: User = Depends(current_user)):
    app = db.get(ExternalApplication, application_id)
    if app is None:
        raise HTTPException(404, "申请不存在")
    if actor.role == "student" and app.student_id != actor.id:
        raise HTTPException(403, "学生只能查看本人申请")
    return application_detail(db, app)


@router.post("/applications/withdraw")
def withdraw_application(body: ApplicationWithdrawIn, db: Session = Depends(get_db),
                         actor: User = Depends(require_roles("student", "counselor"))):
    app, problems = ew.withdraw_application(
        db, actor, body.application_id, body.day, body.note
    )
    if problems:
        db.rollback()
        raise HTTPException(400, "；".join(problems))
    db.commit()
    return {"id": app.id, "status": app.status}


# --------------------------------------------------------------------------- #
# Authenticity review (layer 2) & per-student recognition decision (layer 3)
# --------------------------------------------------------------------------- #
def _authorize_target_node(user: User, node_code: str | None, db: Session) -> None:
    if user.reviewer_node_id is None or node_code is None:
        # Experts without a bound node may handle elective-quota cases.
        if node_code is None:
            return
        raise HTTPException(403, "当前账号未绑定负责的要求项")
    node = db.scalars(
        select(RequirementNode).where(RequirementNode.code == node_code)
    ).first()
    if node is None:
        raise HTTPException(404, f"要求项 {node_code} 不存在")
    owned = db.get(RequirementNode, user.reviewer_node_id)
    cur = node
    while cur is not None:
        if owned is not None and cur.id == owned.id:
            return
        cur = cur.parent
    raise HTTPException(403, f"您不是 {node_code} 的分要求审核员")


@router.post("/authenticity")
def post_authenticity(body: AuthenticityIn, db: Session = Depends(get_db),
                      reviewer: User = Depends(require_roles("requirement_reviewer",
                                                              "college_admin"))):
    rec = db.get(ExternalTranscriptRecord, body.record_id)
    if rec is None:
        raise HTTPException(404, "来源成绩记录不存在")
    app = db.get(ExternalApplication, rec.application_id)
    recognitions = list(app.recognitions)
    node_code = recognitions[0].target_node_code if recognitions else None
    if reviewer.role == "requirement_reviewer":
        _authorize_target_node(reviewer, node_code, db)
    try:
        rec = ew.verify_authenticity(
            db, reviewer, body.record_id, body.verified, body.day, body.note
        )
        db.commit()
        return {"record_id": rec.id, "authenticity_status": rec.authenticity_status}
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e))


@router.get("/recognitions")
def list_recognitions(student_id: int | None = None, status: str | None = None,
                      db: Session = Depends(get_db),
                      actor: User = Depends(current_user)):
    stmt = select(ExternalRecognition).order_by(ExternalRecognition.id)
    if actor.role == "student":
        stmt = stmt.where(ExternalRecognition.student_id == actor.id)
    elif student_id is not None:
        stmt = stmt.where(ExternalRecognition.student_id == student_id)
    if status:
        stmt = stmt.where(ExternalRecognition.status == status)
    rows = db.scalars(stmt).all()
    return [recognition_detail(db, r) for r in rows]


@router.post("/recognitions/decide")
def decide_recognition(body: RecognitionDecisionIn, db: Session = Depends(get_db),
                       reviewer: User = Depends(require_roles("requirement_reviewer",
                                                               "college_admin"))):
    rec = db.get(ExternalRecognition, body.recognition_id)
    if rec is None:
        raise HTTPException(404, "认定事项不存在")
    if reviewer.role == "requirement_reviewer":
        _authorize_target_node(reviewer, rec.target_node_code, db)
    try:
        rec, problems = ew.decide_recognition(
            db, reviewer, body.recognition_id, body.approve, body.day, body.note
        )
        db.commit()
        return {
            "id": rec.id, "status": rec.status,
            "problems": problems, "review_note": rec.review_note,
        }
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e))


# --------------------------------------------------------------------------- #
# Source-side corrections
# --------------------------------------------------------------------------- #
@router.post("/course-versions/freeze")
def freeze_version(body: VersionFreezeIn, db: Session = Depends(get_db),
                   actor: User = Depends(require_roles("college_admin"))):
    try:
        result = ew.freeze_course_version(
            db, actor, body.course_version_id, body.day, body.note
        )
        db.commit()
        return result
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e))


@router.post("/grades/correct")
def correct_external_grade(body: ExternalGradeCorrectIn, db: Session = Depends(get_db),
                           actor: User = Depends(require_roles("college_admin",
                                                               "registrar"))):
    try:
        new_rec, cases = ew.correct_external_grade(
            db, actor, body.record_id, body.new_status, body.day, body.note
        )
        db.commit()
        return {
            "new_record_id": new_rec.id,
            "correction_case_ids": [c.id for c in cases],
            "authenticity_status": new_rec.authenticity_status,
        }
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e))


@router.get("/correction-cases")
def list_cases(db: Session = Depends(get_db),
               _: User = Depends(require_roles("college_admin", "registrar",
                                               "requirement_reviewer", "counselor"))):
    rows = db.scalars(
        select(ExternalCorrectionCase).order_by(ExternalCorrectionCase.id.desc())
    ).all()
    out = []
    for c in rows:
        links = db.scalars(
            select(ExternalCorrectionCaseLink).where(
                ExternalCorrectionCaseLink.case_id == c.id
            )
        ).all()
        out.append({
            "id": c.id, "kind": c.kind,
            "affected_school_code": c.affected_school_code,
            "affected_source_course_code": c.affected_source_course_code,
            "affected_syllabus_version": c.affected_syllabus_version,
            "detail": c.detail, "status": c.status,
            "created_day": c.created_day,
            "resolved_day": c.resolved_day,
            "resolved_note": c.resolved_note,
            "recognition_ids": [link.recognition_id for link in links],
        })
    return out


@router.post("/correction-cases/resolve")
def resolve_case(body: CorrectionResolveIn, db: Session = Depends(get_db),
                 actor: User = Depends(require_roles("college_admin", "registrar"))):
    try:
        case = ew.resolve_correction_case(
            db, actor, body.case_id, body.uphold, body.day, body.note
        )
        db.commit()
        return {"id": case.id, "status": case.status}
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e))


# --------------------------------------------------------------------------- #
# Workload & traceability
# --------------------------------------------------------------------------- #
@router.get("/workload")
def workload(db: Session = Depends(get_db),
             _: User = Depends(current_user)):
    return workload_stats(db)


@router.get("/traceability")
def traceability(student_id: int | None = None, db: Session = Depends(get_db),
                 actor: User = Depends(current_user)):
    rows = traceability_rows(db)
    if actor.role == "student":
        rows = [r for r in rows if r["student_id"] == actor.id]
    elif student_id is not None:
        rows = [r for r in rows if r["student_id"] == student_id]
    return rows
