"""Rule helpers for external (exchange) credit recognition.

Three expert layers are kept explicitly separate:
  1. content equivalence  -> ExternalRecognitionResolution (shared, no student)
  2. the student actually passed -> authenticity review of the student's own
     transcript records
  3. home-creditable amount -> ExternalRecognition per student, capped by the
     resolution; surplus source credits never spill into another requirement.

Quota invariant: within one degree a source pass fact (one transcript record)
has at most one *live* recognition use (partial unique index on
external_recognition_record_uses). Re-using the same source course in another
application can only produce a second record whose recognition is blocked
while the first live use stands.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    ExternalApplication,
    ExternalCorrectionCase,
    ExternalCourseVersion,
    ExternalRecognition,
    ExternalRecognitionRecordUse,
    ExternalRecognitionResolution,
    ExternalResolutionItem,
    ExternalSchool,
    ExternalTranscriptRecord,
)

PSEUDO_PREFIX = "EXT-"
# Expert workload estimates from the task statement (minutes).
CONTENT_REVIEW_MINUTES = 30
PERSONAL_CHECK_MINUTES = 5


def pseudo_code(recognition_id: int) -> str:
    """Synthetic course code under which an approved recognition enters the
    home allocation/requirement tree."""
    return f"{PSEUDO_PREFIX}R{recognition_id}"


def is_pseudo(code: str) -> bool:
    return code.startswith(PSEUDO_PREFIX)


# --------------------------------------------------------------------------- #
# Lookups
# --------------------------------------------------------------------------- #
def get_school(db: Session, school_code: str) -> ExternalSchool | None:
    return db.scalars(
        select(ExternalSchool).where(ExternalSchool.code == school_code)
    ).first()


def get_version(db: Session, version_id: int) -> ExternalCourseVersion | None:
    return db.get(ExternalCourseVersion, version_id)


def version_out(db: Session, v: ExternalCourseVersion) -> dict:
    school = db.get(ExternalSchool, v.school_id)
    return {
        "id": v.id,
        "school_id": v.school_id,
        "school_code": school.code if school else "",
        "school_name": school.name if school else "",
        "source_course_code": v.source_course_code,
        "source_course_name": v.source_course_name,
        "syllabus_version": v.syllabus_version,
        "half_credits": v.half_credits,
        "frozen": v.frozen,
        "freeze_note": v.freeze_note,
    }


def resolution_item_versions(db: Session, resolution_id: int) -> list[ExternalCourseVersion]:
    rows = db.scalars(
        select(ExternalResolutionItem)
        .where(ExternalResolutionItem.resolution_id == resolution_id)
        .order_by(ExternalResolutionItem.id)
    ).all()
    return [db.get(ExternalCourseVersion, r.external_course_version_id) for r in rows]


def live_use_for_record(
    db: Session, record_id: int, exclude_recognition_id: int | None = None
) -> ExternalRecognitionRecordUse | None:
    """The one live (quota-occupying) use of a transcript record, if any."""
    rows = db.scalars(
        select(ExternalRecognitionRecordUse).where(
            ExternalRecognitionRecordUse.transcript_record_id == record_id,
            ExternalRecognitionRecordUse.released.is_(False),
        )
    ).all()
    for use in rows:
        if exclude_recognition_id is not None and use.recognition_id == exclude_recognition_id:
            continue
        return use
    return None


def live_version_use(
    db: Session, student_id: int, version_id: int,
    exclude_recognition_id: int | None = None,
) -> int | None:
    """A live recognition in this degree already consuming a pass fact of the
    given source version. Quota attaches to the source pass fact, so a second
    transcript row of the same version cannot start a second recognition."""
    record_ids = {
        r.id
        for r in db.scalars(
            select(ExternalTranscriptRecord).where(
                ExternalTranscriptRecord.external_course_version_id == version_id
            )
        ).all()
    }
    if not record_ids:
        return None
    uses = db.scalars(
        select(ExternalRecognitionRecordUse).where(
            ExternalRecognitionRecordUse.transcript_record_id.in_(record_ids),
            ExternalRecognitionRecordUse.released.is_(False),
        )
    ).all()
    for use in uses:
        recognition = db.get(ExternalRecognition, use.recognition_id)
        if recognition is None or recognition.student_id != student_id:
            continue
        if exclude_recognition_id is not None and recognition.id == exclude_recognition_id:
            continue
        return recognition.id
    return None


# private alias kept for callers in this module
_live_version_use = live_version_use


def recognition_records(db: Session, recognition_id: int) -> list[ExternalTranscriptRecord]:
    uses = db.scalars(
        select(ExternalRecognitionRecordUse).where(
            ExternalRecognitionRecordUse.recognition_id == recognition_id
        )
    ).all()
    return [db.get(ExternalTranscriptRecord, u.transcript_record_id) for u in uses]


# --------------------------------------------------------------------------- #
# Per-recognition validation (the three layers)
# --------------------------------------------------------------------------- #
@dataclass
class RecognitionCheck:
    ok: bool
    problems: list[str]
    records: list[ExternalTranscriptRecord]
    source_half_credits: int


def check_recognition(db: Session, recognition: ExternalRecognition) -> RecognitionCheck:
    """Validate a pending recognition against the shared resolution and the
    student's own evidence. Returns concrete unmet conditions."""
    problems: list[str] = []
    resolution = db.get(ExternalRecognitionResolution, recognition.resolution_id)
    if resolution is None:
        return RecognitionCheck(False, ["内容认定决议不存在"], [], 0)
    if resolution.status != "active":
        problems.append(
            f"通用内容决议 #{resolution.id} 状态为 {resolution.status}，"
            "新预审已暂停，须先处理更正案件"
        )
    required_versions = resolution_item_versions(db, resolution.id)
    records = recognition_records(db, recognition.id)
    by_version = {r.external_course_version_id: r for r in records}

    # Layer 1: the explicit source set of the resolution must be complete.
    missing = []
    for v in required_versions:
        rec = by_version.get(v.id)
        if rec is None:
            missing.append(f"{v.source_course_code}@{v.syllabus_version}")
            continue
        if rec.voided:
            problems.append(
                f"来源成绩 {v.source_course_code}@{v.syllabus_version} 的原始记录已失效，"
                "须补新材料"
            )
        elif rec.grade_status != "passed":
            problems.append(
                f"来源课程 {v.source_course_code}@{v.syllabus_version} "
                f"本人成绩为 {rec.grade_status}，非有效通过"
            )
    if missing:
        problems.append(
            "组合只齐一半：缺少决议要求的来源课程版本 " + "、".join(missing)
        )

    # Layer 2: the student's actual pass must be independently verified.
    unverified = [
        db.get(ExternalCourseVersion, r.external_course_version_id).source_course_code
        for r in records
        if not r.voided and r.authenticity_status != "verified"
    ]
    if unverified:
        problems.append("本人材料真实性尚未核实：" + "、".join(sorted(set(unverified))))

    # Layer 3: quota occupation — each source fact counts at most once.
    # Two distinct applications may contain separate transcript rows for the
    # SAME source version (a re-application); they still spend the same source
    # pass fact within one degree, so we check at record level and at
    # (student, source version) level.
    for rec in records:
        live = live_use_for_record(db, rec.id, exclude_recognition_id=recognition.id)
        if live is not None:
            owner = db.get(ExternalRecognition, live.recognition_id)
            problems.append(
                f"来源通过事实（记录 #{rec.id}）的认定额度已被认定 #{live.recognition_id}"
                f"（学生 #{owner.student_id if owner else '?'}）占用，不能重复使用"
            )
        other = _live_version_use(
            db, recognition.student_id, rec.external_course_version_id,
            exclude_recognition_id=recognition.id,
        )
        if other is not None:
            v = db.get(ExternalCourseVersion, rec.external_course_version_id)
            problems.append(
                f"同源课程 {v.source_course_code}@{v.syllabus_version} 的通过事实"
                f"已被本学位认定 #{other} 占用；新申请的同名来源成绩不能重复认定"
            )

    source_total = sum(r.original_half_credits for r in records if not r.voided)
    if source_total < resolution.required_source_half_credits:
        problems.append(
            f"来源学分合计 {source_total / 2:g} 低于组合要求 "
            f"{resolution.required_source_half_credits / 2:g} 学分"
        )
    return RecognitionCheck(not problems, problems, records, source_total)


def surplus_half_credits(recognition: ExternalRecognition, source_half_credits: int) -> int:
    """Source credits beyond the approved home target are displayed as
    non-counted; they are never pushed into another requirement automatically."""
    return max(0, source_half_credits - recognition.granted_half_credits)


# --------------------------------------------------------------------------- #
# Augmentation of the home audit engine
# --------------------------------------------------------------------------- #
def approved_recognitions(
    db: Session, student_id: int, program_id: int
) -> list[ExternalRecognition]:
    return list(db.scalars(
        select(ExternalRecognition).where(
            ExternalRecognition.student_id == student_id,
            ExternalRecognition.program_id == program_id,
            ExternalRecognition.status.in_(["approved", "corrected"]),
        )
    ).all())


def build_formal_augment(
    db: Session, student_id: int, program_id: int,
    entries: list[dict] | None = None,
) -> tuple[dict, dict[str, set[str]], list[str], list[ExternalRecognition]]:
    """Build (extra_passed, leaf_accept_map, problems, recognitions) for the
    home rule engine.

    ``entries`` optionally restricts to recognitions explicitly chosen in a
    formal-review payload; otherwise every approved recognition is offered.
    Recognitions only ever contribute their *granted* home credits, capped by
    the resolution, so source surplus can never inflate the total.
    """
    extra_passed: dict = {}
    accept: dict[str, set[str]] = {}
    problems: list[str] = []
    chosen: list[ExternalRecognition] = []
    recs = approved_recognitions(db, student_id, program_id)
    wanted = None
    if entries is not None:
        wanted = {rid for e in entries for rid in e.get("recognition_ids", [])}
    for rec in recs:
        if wanted is not None and rec.id not in wanted:
            continue
        resolution = db.get(ExternalRecognitionResolution, rec.resolution_id)
        if resolution is None or resolution.status != "active":
            problems.append(
                f"校外认定 #{rec.id} 依据的通用决议已暂停（{resolution.status if resolution else '缺失'}），"
                "新预审暂停"
            )
            continue
        check = check_recognition(db, rec)
        if not check.ok:
            problems.append(f"校外认定 #{rec.id} 不成立：" + "；".join(check.problems))
            continue
        code = pseudo_code(rec.id)
        extra_passed[code] = SimpleNamespace(half_credits=rec.granted_half_credits)
        if rec.target_node_code:
            accept.setdefault(rec.target_node_code, set()).add(code)
        chosen.append(rec)
    return extra_passed, accept, problems, chosen


def adopted_augment(
    db: Session, student_id: int, program_id: int
) -> tuple[dict, dict[str, set[str]]]:
    """Pseudo passed-courses for recognitions already adopted into a formal
    review, so the preserved allocation still evaluates after a basis void."""
    extra_passed: dict = {}
    accept: dict[str, set[str]] = {}
    rows = db.scalars(
        select(ExternalRecognition).where(
            ExternalRecognition.student_id == student_id,
            ExternalRecognition.program_id == program_id,
            ExternalRecognition.formally_adopted.is_(True),
        )
    ).all()
    for rec in rows:
        code = pseudo_code(rec.id)
        extra_passed[code] = SimpleNamespace(half_credits=rec.granted_half_credits)
        if rec.target_node_code:
            accept.setdefault(rec.target_node_code, set()).add(code)
    return extra_passed, accept


# --------------------------------------------------------------------------- #
# Overview / traceability / workload
# --------------------------------------------------------------------------- #
def recognition_detail(db: Session, rec: ExternalRecognition) -> dict:
    resolution = db.get(ExternalRecognitionResolution, rec.resolution_id)
    records = recognition_records(db, rec.id)
    source_total = sum(r.original_half_credits for r in records if not r.voided)
    record_rows = []
    for r in records:
        v = db.get(ExternalCourseVersion, r.external_course_version_id)
        school = db.get(ExternalSchool, v.school_id) if v else None
        record_rows.append({
            "record_id": r.id,
            "school_code": school.code if school else "",
            "school_name": school.name if school else "",
            "source_course_code": v.source_course_code if v else "",
            "source_course_name": v.source_course_name if v else "",
            "syllabus_version": v.syllabus_version if v else "",
            "term": r.term,
            "grade_status": r.grade_status,
            "original_half_credits": r.original_half_credits,
            "authenticity_status": r.authenticity_status,
            "authenticity_note": r.authenticity_note,
            "voided": r.voided,
            "void_note": r.void_note,
        })
    surplus = surplus_half_credits(rec, source_total)
    return {
        "id": rec.id,
        "application_id": rec.application_id,
        "student_id": rec.student_id,
        "resolution_id": rec.resolution_id,
        "resolution_status": resolution.status if resolution else None,
        "target_kind": rec.target_kind,
        "target_node_code": rec.target_node_code,
        "target_title": rec.target_title,
        "granted_half_credits": rec.granted_half_credits,
        "source_half_credits": source_total,
        "surplus_half_credits": surplus,
        "surplus_reason": (
            f"来源多出 {surplus / 2:g} 学分不予计入：认定只增加批准目标 "
            f"{rec.granted_half_credits / 2:g} 学分，不自动塞入其他要求"
            if surplus else ""
        ),
        "status": rec.status,
        "review_note": rec.review_note,
        "reviewed_day": rec.reviewed_day,
        "formally_adopted": rec.formally_adopted,
        "formal_review_id": rec.formal_review_id,
        "correction_case_id": rec.correction_case_id,
        "pseudo_code": pseudo_code(rec.id),
        "records": record_rows,
    }


def application_detail(db: Session, app: ExternalApplication) -> dict:
    return {
        "id": app.id,
        "student_id": app.student_id,
        "program_id": app.program_id,
        "status": app.status,
        "submitted_by": app.submitted_by,
        "submitted_day": app.submitted_day,
        "decided_day": app.decided_day,
        "note": app.note,
        "records": [
            {
                "record_id": r.id,
                "external_course_version_id": r.external_course_version_id,
                "term": r.term,
                "grade_status": r.grade_status,
                "original_half_credits": r.original_half_credits,
                "authenticity_status": r.authenticity_status,
                "authenticity_note": r.authenticity_note,
                "voided": r.voided,
                "void_note": r.void_note,
            }
            for r in app.records
        ],
        "recognitions": [recognition_detail(db, r) for r in app.recognitions],
    }


def workload_stats(db: Session) -> dict:
    """Real task counts on the chosen shared-resolution route."""
    resolutions = db.scalars(select(ExternalRecognitionResolution)).all()
    records = db.scalars(select(ExternalTranscriptRecord)).all()
    live_records = [r for r in records if not r.voided]
    verified = [r for r in live_records if r.authenticity_status == "verified"]
    pending_auth = [
        r for r in live_records
        if r.authenticity_status == "unverified"
        and db.get(ExternalApplication, r.application_id).status
        not in ("withdrawn", "rejected")
    ]
    pending_rec = db.scalars(
        select(ExternalRecognition).where(
            ExternalRecognition.status.in_(["pending", "waiting_material"])
        )
    ).all()
    open_cases = db.scalars(
        select(ExternalCorrectionCase).where(ExternalCorrectionCase.status == "open")
    ).all()
    return {
        "route": "shared_resolution",
        "content_reviews": len(resolutions),
        "content_review_minutes": len(resolutions) * CONTENT_REVIEW_MINUTES,
        "personal_checks_done": len(verified),
        "personal_check_minutes": len(verified) * PERSONAL_CHECK_MINUTES,
        "pending_authenticity": len(pending_auth),
        "pending_recognitions": len(pending_rec),
        "open_correction_cases": len(open_cases),
        "total_minutes_spent": len(resolutions) * CONTENT_REVIEW_MINUTES
        + len(verified) * PERSONAL_CHECK_MINUTES,
        "formula": {
            "shared_route_20": 30 + 20 * 5,
            "per_case_route_20": 20 * (30 + 5),
            "content_minutes": CONTENT_REVIEW_MINUTES,
            "personal_minutes": PERSONAL_CHECK_MINUTES,
        },
    }


def traceability_rows(db: Session) -> list[dict]:
    """Every source fact -> recognition -> home target -> formal review."""
    uses = db.scalars(select(ExternalRecognitionRecordUse)).all()
    out = []
    for use in uses:
        rec = db.get(ExternalTranscriptRecord, use.transcript_record_id)
        recognition = db.get(ExternalRecognition, use.recognition_id)
        if rec is None or recognition is None:
            continue
        v = db.get(ExternalCourseVersion, rec.external_course_version_id)
        school = db.get(ExternalSchool, v.school_id) if v else None
        out.append({
            "student_id": recognition.student_id,
            "school_code": school.code if school else "",
            "source_course_code": v.source_course_code if v else "",
            "syllabus_version": v.syllabus_version if v else "",
            "term": rec.term,
            "grade_status": rec.grade_status,
            "record_id": rec.id,
            "recognition_id": recognition.id,
            "target_title": recognition.target_title,
            "target_node_code": recognition.target_node_code,
            "granted_half_credits": recognition.granted_half_credits,
            "status": recognition.status,
            "released": use.released,
            "formal_review_id": recognition.formal_review_id,
            "correction_case_id": recognition.correction_case_id,
        })
    return out
