"""ORM models for the degree audit application.

Domain rules encoded here:
- Courses have a stable code; same name with different code is a different course.
- Credits are integer *half-credits* (half_credits column); 1 credit = 2 half credits.
- Grade facts are one of passed / failed / in_progress / unknown.
- The chosen cross-requirement recognition protocol is the *candidate route*:
  requirement reviewers grant CONDITIONAL approvals on explicit course sets;
  the registrar formalises one whole allocation at a time, at which point every
  course receives an exclusive formal usage for exactly one requirement.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base

def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- #
# Identity / org
# --------------------------------------------------------------------------- #
class Department(Base):
    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)


class User(Base):
    """Local account. Roles: student / counselor / college_admin /
    requirement_reviewer / registrar."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    password: Mapped[str] = mapped_column(String(120))  # local demo accounts, plaintext by design
    display_name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(40))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    # For reviewers: which requirement tree node they are responsible for
    reviewer_node_id: Mapped[int | None] = mapped_column(ForeignKey("requirement_nodes.id"))
    # For students: which program version applies
    program_id: Mapped[int | None] = mapped_column(ForeignKey("programs.id"))

    department: Mapped[Department | None] = relationship()


# --------------------------------------------------------------------------- #
# Catalog / programs / requirement tree
# --------------------------------------------------------------------------- #
class Course(Base):
    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160))
    half_credits: Mapped[int] = mapped_column(Integer)  # integer half-credits
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))


class Program(Base):
    """A training program version maintained by the college."""

    __tablename__ = "programs"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    version: Mapped[str] = mapped_column(String(40))
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    nodes: Mapped[list["RequirementNode"]] = relationship(
        back_populates="program", cascade="all, delete-orphan"
    )

    __table_args__ = (UniqueConstraint("name", "version", name="uq_program_version"),)


class RequirementNode(Base):
    """Controlled requirement tree.

    node_type:
      - all:      every child must be satisfied
      - at_least: at least ``min_groups`` child sub-groups satisfied
      - credits:  accepted courses must total >= min_half_credits half credits
      - leaf:     acceptance is driven by allowed course codes / substitutions
    """

    __tablename__ = "requirement_nodes"

    id: Mapped[int] = mapped_column(primary_key=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("requirement_nodes.id"))
    code: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(160))
    node_type: Mapped[str] = mapped_column(String(20))
    min_groups: Mapped[int | None] = mapped_column(Integer)
    min_half_credits: Mapped[int | None] = mapped_column(Integer)
    # leaf-only: comma separated allowed stable course codes
    allowed_course_codes: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    program: Mapped[Program] = relationship(back_populates="nodes")
    children: Mapped[list["RequirementNode"]] = relationship(
        back_populates="parent",
        cascade="all, delete-orphan",
        order_by="RequirementNode.sort_order",
    )
    parent: Mapped["RequirementNode | None"] = relationship(
        back_populates="children", remote_side="RequirementNode.id"
    )

    __table_args__ = (
        UniqueConstraint("program_id", "code", name="uq_node_program_code"),
        CheckConstraint(
            "node_type in ('all','at_least','credits','leaf')", name="ck_node_type"
        ),
    )


# --------------------------------------------------------------------------- #
# Student grade facts
# --------------------------------------------------------------------------- #
class GradeFact(Base):
    """A grade fact for one student + one course code.

    Repeats are separate rows; the program rule says exactly one effective
    passing attempt counts. ``voided`` marks a fact whose basis was corrected
    (grade correction) after it had been relied upon.
    """

    __tablename__ = "grade_facts"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    course_code: Mapped[str] = mapped_column(String(30), index=True)
    status: Mapped[str] = mapped_column(String(20))  # passed / failed / in_progress / unknown
    half_credits: Mapped[int] = mapped_column(Integer)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    term: Mapped[str] = mapped_column(String(20))
    recorded_day: Mapped[int] = mapped_column(Integer, default=0)  # demo day index
    voided: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(String(200))

    __table_args__ = (
        # Only one *live* fact per (student, course, attempt); voided rows are
        # retained as history and may share the attempt number.
        Index(
            "uq_grade_attempt_live",
            "student_id", "course_code", "attempt",
            unique=True,
            sqlite_where=text("voided = 0"),
        ),
        CheckConstraint(
            "status in ('passed','failed','in_progress','unknown')", name="ck_grade_status"
        ),
    )


# --------------------------------------------------------------------------- #
# Substitutions / exemptions (per-student, per-program, per-target requirement)
# --------------------------------------------------------------------------- #
class Substitution(Base):
    """Approved substitution: this student may use ``source_course_code`` for
    ``target_node_code`` under ``program_id``. Name similarity is never enough.
    """

    __tablename__ = "substitutions"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"))
    target_node_code: Mapped[str] = mapped_column(String(40))
    source_course_code: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="approved")  # approved / revoked
    created_day: Mapped[int] = mapped_column(Integer, default=0)
    revoked_day: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(String(200))


class Exemption(Base):
    """Approved exemption of a *required item* (a leaf). It removes the
    requirement to satisfy that item but grants NO credits."""

    __tablename__ = "exemptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"))
    node_code: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="approved")
    created_day: Mapped[int] = mapped_column(Integer, default=0)
    revoked_day: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(String(200))


# --------------------------------------------------------------------------- #
# Classification candidates & conditional approvals (candidate route)
# --------------------------------------------------------------------------- #
class ClassificationCandidate(Base):
    """A concrete proposal by student or counselor: use a specific course for
    a specific requirement leaf."""

    __tablename__ = "classification_candidates"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"))
    node_code: Mapped[str] = mapped_column(String(40), index=True)
    course_code: Mapped[str] = mapped_column(String(30), index=True)
    status: Mapped[str] = mapped_column(String(30), default="proposed")
    # proposed / conditionally_approved / rejected / superseded / formalized
    submitted_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    submitted_day: Mapped[int] = mapped_column(Integer, default=0)
    decided_day: Mapped[int | None] = mapped_column(Integer)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decision_note: Mapped[str | None] = mapped_column(String(300))
    # Set when formalised inside a registrar review
    formal_review_id: Mapped[int | None] = mapped_column(ForeignKey("formal_reviews.id"))

    __table_args__ = (
        UniqueConstraint(
            "student_id", "program_id", "node_code", "course_code",
            name="uq_candidate_triple",
        ),
    )


class ConditionalApproval(Base):
    """Reviewer decision on an explicit course SET for a requirement node.

    Conditional = the set meets the node's own conditions, but no course is
    formally occupied until the registrar confirms a whole consistent
    allocation. Approvals are scoped to exactly the listed courses; they are
    not open-ended permission to swap in other courses later.
    """

    __tablename__ = "conditional_approvals"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"))
    node_code: Mapped[str] = mapped_column(String(40), index=True)
    # comma separated course codes explicitly covered by this approval
    course_codes: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active / withdrawn
    reviewer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_day: Mapped[int] = mapped_column(Integer, default=0)
    withdrawn_day: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(String(300))


# --------------------------------------------------------------------------- #
# Formal whole reviews (registrar) & formal usages
# --------------------------------------------------------------------------- #
class FormalReview(Base):
    """The registrar's whole-program pre-audit. A review only becomes
    ``confirmed`` when the entire allocation is simultaneously satisfiable."""

    __tablename__ = "formal_reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"))
    status: Mapped[str] = mapped_column(String(30), default="draft")
    # draft / confirmed / issued_basis_void
    created_day: Mapped[int] = mapped_column(Integer, default=0)
    confirmed_day: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # snapshot of the allocation: list of {node_code, course_code}
    allocation_json: Mapped[str | None] = mapped_column(Text)
    result_note: Mapped[str | None] = mapped_column(String(500))
    # set when a later basis correction voids the basis this review relied on
    basis_voided_day: Mapped[int | None] = mapped_column(Integer)

    usages: Mapped[list["FormalUsage"]] = relationship(
        back_populates="review", cascade="all, delete-orphan"
    )


class FormalUsage(Base):
    """Exclusive formal usage: within one degree's confirmed allocation a
    course code appears at most once."""

    __tablename__ = "formal_usages"

    id: Mapped[int] = mapped_column(primary_key=True)
    review_id: Mapped[int] = mapped_column(ForeignKey("formal_reviews.id"))
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"))
    node_code: Mapped[str] = mapped_column(String(40))
    course_code: Mapped[str] = mapped_column(String(30))
    half_credits: Mapped[int] = mapped_column(Integer)

    review: Mapped[FormalReview] = relationship(back_populates="usages")

    __table_args__ = (
        UniqueConstraint(
            "student_id", "program_id", "course_code", name="uq_formal_one_use_per_course"
        ),
    )


# --------------------------------------------------------------------------- #
# Objections / corrections / audit trail
# --------------------------------------------------------------------------- #
class Objection(Base):
    """Student objection against an audit conclusion."""

    __tablename__ = "objections"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    review_id: Mapped[int | None] = mapped_column(ForeignKey("formal_reviews.id"))
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open / answered
    created_day: Mapped[int] = mapped_column(Integer, default=0)
    answer: Mapped[str | None] = mapped_column(Text)
    answered_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class CorrectionTodo(Base):
    """Opened when grade correction / program change / substitution withdrawal
    undermines the basis of an unconfirmed review, or after a confirmed review
    (original allocation is preserved, a correction todo is opened)."""

    __tablename__ = "correction_todos"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    review_id: Mapped[int | None] = mapped_column(ForeignKey("formal_reviews.id"))
    kind: Mapped[str] = mapped_column(String(40))
    # grade_correction / program_change / substitution_revoked / exemption_revoked
    detail: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open / resolved
    created_day: Mapped[int] = mapped_column(Integer, default=0)
    resolved_day: Mapped[int | None] = mapped_column(Integer)
    resolved_note: Mapped[str | None] = mapped_column(String(300))


class AuditLog(Base):
    """Every request / approval / withdrawal / formal confirmation / correction
    is recorded here so the timeline can be compared truthfully."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    day: Mapped[int] = mapped_column(Integer, default=0)
    action: Mapped[str] = mapped_column(String(80))
    detail: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# --------------------------------------------------------------------------- #
# External (exchange) credit recognition
#
# Chosen expert organisation (the task allows one of two): the *shared content
# resolution* route. College experts approve once, per source-school + syllabus
# version, which source course versions jointly cover which home target; each
# student then still gets an independent authenticity check and their own
# approval. The shared resolution is never a personal permit: it contains no
# student reference and cannot carry case-specific exceptions.
# --------------------------------------------------------------------------- #
class ExternalSchool(Base):
    """A source (external) school. The stable identity is the school code;
    same-named schools with different codes are different organisations
    (a syllabus correction at one never touches the other)."""

    __tablename__ = "external_schools"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160))


class ExternalCourseVersion(Base):
    """One versioned teaching entry at a source school, identified by the
    *stable source course code* + syllabus version. Two rows that differ in
    syllabus version are different content objects."""

    __tablename__ = "external_course_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    school_id: Mapped[int] = mapped_column(ForeignKey("external_schools.id"), index=True)
    source_course_code: Mapped[str] = mapped_column(String(40), index=True)
    source_course_name: Mapped[str] = mapped_column(String(160))
    syllabus_version: Mapped[str] = mapped_column(String(40))
    half_credits: Mapped[int] = mapped_column(Integer)  # credits as awarded by the source
    # A version flagged wrong (e.g. mislabelled syllabus) is frozen: no new
    # pre-reviews may rely on it. The row is never deleted so history survives.
    frozen: Mapped[bool] = mapped_column(Boolean, default=False)
    freeze_note: Mapped[str | None] = mapped_column(String(300))

    __table_args__ = (
        UniqueConstraint(
            "school_id", "source_course_code", "syllabus_version",
            name="uq_external_course_version",
        ),
    )


class ExternalRecognitionResolution(Base):
    """Shared *content* decision by college experts: an explicit set of
    external course versions (same school, same syllabus version) jointly
    covers one home target, and at most ``granted_half_credits`` home credits
    may be granted per student for that target.

    Target kinds:
      - home_course: recognised AS a specific home course (node_code set,
        granted credits only, surplus source credits never spill elsewhere);
      - elective_quota: recognised as elective quota without a concrete course
        code (node_code may be null; only a credit allowance exists).

    A resolution holds no student id and therefore can never encode a personal
    exception. Case-specific permits live on ExternalRecognition per student.
    """

    __tablename__ = "external_recognition_resolutions"

    id: Mapped[int] = mapped_column(primary_key=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"), index=True)
    target_kind: Mapped[str] = mapped_column(String(20))  # home_course / elective_quota
    target_node_code: Mapped[str | None] = mapped_column(String(40))
    target_title: Mapped[str] = mapped_column(String(160))
    granted_half_credits: Mapped[int] = mapped_column(Integer)
    # minimum total source half credits the group must cover to count
    required_source_half_credits: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active / frozen / revoked
    expert_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_day: Mapped[int] = mapped_column(Integer, default=0)
    frozen_day: Mapped[int | None] = mapped_column(Integer)
    freeze_note: Mapped[str | None] = mapped_column(String(300))
    expert_note: Mapped[str | None] = mapped_column(String(400))

    items: Mapped[list["ExternalResolutionItem"]] = relationship(
        back_populates="resolution", cascade="all, delete-orphan",
        order_by="ExternalResolutionItem.id",
    )

    __table_args__ = (
        CheckConstraint(
            "target_kind in ('home_course','elective_quota')",
            name="ck_resolution_target_kind",
        ),
        CheckConstraint(
            "status in ('active','frozen','revoked')", name="ck_resolution_status"
        ),
    )


class ExternalResolutionItem(Base):
    """One member course version of a shared resolution's explicit set."""

    __tablename__ = "external_resolution_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    resolution_id: Mapped[int] = mapped_column(
        ForeignKey("external_recognition_resolutions.id"), index=True
    )
    external_course_version_id: Mapped[int] = mapped_column(
        ForeignKey("external_course_versions.id")
    )

    resolution: Mapped[ExternalRecognitionResolution] = relationship(
        back_populates="items"
    )


class ExternalApplication(Base):
    """A student's external credit recognition application. It bundles the
    structured fictional transcript entries the student submitted and the
    per-person recognition decisions.

    Lifecycle:
      submitted -> under_review -> approved / rejected / waiting_material
      A student may withdraw a *submitted* application (nothing adopted yet),
      which releases its quota occupation. Once any recognition inside it has
      entered a formal pre-audit, withdrawal is refused: a correction case is
      required instead, the original file is never deleted.
    """

    __tablename__ = "external_applications"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"))
    status: Mapped[str] = mapped_column(String(30), default="submitted")
    # submitted / under_review / waiting_material / approved / rejected /
    # withdrawn / correction_pending / corrected
    submitted_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    submitted_day: Mapped[int] = mapped_column(Integer, default=0)
    decided_day: Mapped[int | None] = mapped_column(Integer)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(String(400))

    records: Mapped[list["ExternalTranscriptRecord"]] = relationship(
        back_populates="application", cascade="all, delete-orphan",
        order_by="ExternalTranscriptRecord.id",
    )
    recognitions: Mapped[list["ExternalRecognition"]] = relationship(
        back_populates="application", cascade="all, delete-orphan",
        order_by="ExternalRecognition.id",
    )

    __table_args__ = (
        CheckConstraint(
            "status in ('submitted','under_review','waiting_material','approved',"
            "'rejected','withdrawn','correction_pending','corrected')",
            name="ck_external_application_status",
        ),
    )


class ExternalTranscriptRecord(Base):
    """One structured fictional transcript line submitted by the student:
    source school, stable source course code, study term, syllabus version,
    grade and original source credits. No OCR / real university API involved."""

    __tablename__ = "external_transcript_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("external_applications.id"), index=True
    )
    external_course_version_id: Mapped[int] = mapped_column(
        ForeignKey("external_course_versions.id")
    )
    term: Mapped[str] = mapped_column(String(20))
    grade_status: Mapped[str] = mapped_column(String(20))  # passed / failed / in_progress / unknown
    original_half_credits: Mapped[int] = mapped_column(Integer)
    # authenticity review of THIS student's OWN evidence
    authenticity_status: Mapped[str] = mapped_column(String(20), default="unverified")
    # unverified / verified / disputed
    authenticity_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    authenticity_day: Mapped[int | None] = mapped_column(Integer)
    authenticity_note: Mapped[str | None] = mapped_column(String(300))
    # when the source later confirms a syllabus mislabel / grade correction,
    # the original record is retained but flagged; a correction case is opened.
    voided: Mapped[bool] = mapped_column(Boolean, default=False)
    void_note: Mapped[str | None] = mapped_column(String(300))

    application: Mapped[ExternalApplication] = relationship(back_populates="records")

    __table_args__ = (
        CheckConstraint(
            "grade_status in ('passed','failed','in_progress','unknown')",
            name="ck_external_grade_status",
        ),
        CheckConstraint(
            "authenticity_status in ('unverified','verified','disputed')",
            name="ck_authenticity_status",
        ),
    )


class ExternalRecognition(Base):
    """The per-student recognition decision (layer 3: home-creditable amount).
    Every student must be independently approved even when the shared content
    resolution is reused.

    Quota rule: within one degree, a source pass fact (one transcript record)
    can be counted by at most one recognition — the unique index below enforces
    that no live recognition reuses the same record twice. Re-applying the same
    source course in a second application can only create a new record whose
    recognition is blocked while the earlier live recognition still occupies
    the fact.
    """

    __tablename__ = "external_recognitions"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("external_applications.id"), index=True
    )
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"))
    resolution_id: Mapped[int] = mapped_column(
        ForeignKey("external_recognition_resolutions.id")
    )
    target_kind: Mapped[str] = mapped_column(String(20))  # home_course / elective_quota
    target_node_code: Mapped[str | None] = mapped_column(String(40))
    target_title: Mapped[str] = mapped_column(String(160))
    # the home credits actually granted — never more than the resolution cap,
    # never inflated by surplus source credits
    granted_half_credits: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), default="pending")
    # pending / approved / rejected / waiting_material / voided / corrected
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_day: Mapped[int | None] = mapped_column(Integer)
    review_note: Mapped[str | None] = mapped_column(String(400))
    # set once the recognition has been adopted into a confirmed formal review;
    # after that the occupied source facts cannot be silently released
    formally_adopted: Mapped[bool] = mapped_column(Boolean, default=False)
    formal_review_id: Mapped[int | None] = mapped_column(ForeignKey("formal_reviews.id"))
    # correction case linkage when the source basis changes afterwards
    correction_case_id: Mapped[int | None] = mapped_column(
        ForeignKey("external_correction_cases.id")
    )

    application: Mapped[ExternalApplication] = relationship(back_populates="recognitions")

    __table_args__ = (
        CheckConstraint(
            "target_kind in ('home_course','elective_quota')",
            name="ck_recognition_target_kind",
        ),
        CheckConstraint(
            "status in ('pending','approved','rejected','waiting_material',"
            "'voided','corrected')", name="ck_recognition_status"
        ),
    )


class ExternalRecognitionRecordUse(Base):
    """Association row: which transcript record (source pass fact) occupies
    quota in which recognition. Unique on the record for live uses so a source
    fact can never be counted twice within the same degree."""

    __tablename__ = "external_recognition_record_uses"

    id: Mapped[int] = mapped_column(primary_key=True)
    recognition_id: Mapped[int] = mapped_column(
        ForeignKey("external_recognitions.id"), index=True
    )
    transcript_record_id: Mapped[int] = mapped_column(
        ForeignKey("external_transcript_records.id"), index=True
    )
    # live uses occupy quota; released rows are kept for the audit trail
    released: Mapped[bool] = mapped_column(Boolean, default=False)

    __table_args__ = (
        Index(
            "uq_external_fact_single_live_use",
            "transcript_record_id",
            unique=True,
            sqlite_where=text("released = 0"),
        ),
    )


class ExternalCorrectionCase(Base):
    """Opened when the source later confirms a syllabus-version mislabel or a
    grade correction. It locates every personal recognition referencing the
    affected version/combination, pauses new pre-reviews (resolution frozen),
    and preserves the original grades and expert reasoning verbatim."""

    __tablename__ = "external_correction_cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))  # syllabus_mislabel / grade_correction
    affected_school_code: Mapped[str] = mapped_column(String(30))
    affected_source_course_code: Mapped[str] = mapped_column(String(40))
    affected_syllabus_version: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open / resolved
    created_day: Mapped[int] = mapped_column(Integer, default=0)
    resolved_day: Mapped[int | None] = mapped_column(Integer)
    resolved_note: Mapped[str | None] = mapped_column(String(400))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


class ExternalCorrectionCaseLink(Base):
    """A correction case may touch several personal recognitions, and one
    recognition may accumulate several cases over its life; this keeps every
    link instead of overwriting a single case id."""

    __tablename__ = "external_correction_case_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("external_correction_cases.id"), index=True
    )
    recognition_id: Mapped[int] = mapped_column(
        ForeignKey("external_recognitions.id"), index=True
    )
