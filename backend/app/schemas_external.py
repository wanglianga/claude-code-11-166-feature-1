"""Pydantic schemas for external (exchange) credit recognition."""
from __future__ import annotations

from pydantic import BaseModel, Field


# --------------------------------------------------------------------------- #
# Source schools / versioned course entries
# --------------------------------------------------------------------------- #
class SchoolIn(BaseModel):
    code: str
    name: str


class SchoolOut(SchoolIn):
    id: int
    model_config = {"from_attributes": True}


class CourseVersionIn(BaseModel):
    school_code: str
    source_course_code: str
    source_course_name: str
    syllabus_version: str
    half_credits: int = Field(ge=1)


class CourseVersionOut(BaseModel):
    id: int
    school_id: int
    school_code: str
    school_name: str
    source_course_code: str
    source_course_name: str
    syllabus_version: str
    half_credits: int
    frozen: bool
    freeze_note: str | None = None


# --------------------------------------------------------------------------- #
# Shared content resolutions (expert layer 1: content equivalence)
# --------------------------------------------------------------------------- #
class ResolutionIn(BaseModel):
    target_kind: str  # home_course / elective_quota
    target_node_code: str | None = None
    target_title: str
    granted_half_credits: int = Field(ge=1)
    required_source_half_credits: int = Field(ge=1)
    item_version_ids: list[int] = Field(min_length=1)
    expert_note: str | None = None
    day: int = 0


class ResolutionOut(BaseModel):
    id: int
    program_id: int
    target_kind: str
    target_node_code: str | None
    target_title: str
    granted_half_credits: int
    required_source_half_credits: int
    status: str
    expert_id: int
    created_day: int
    frozen_day: int | None
    freeze_note: str | None
    expert_note: str | None
    items: list[CourseVersionOut]


class ResolutionFreezeIn(BaseModel):
    resolution_id: int
    note: str | None = None
    day: int = 0


# --------------------------------------------------------------------------- #
# Student applications, transcript records, per-student recognitions
# --------------------------------------------------------------------------- #
class TranscriptRecordIn(BaseModel):
    external_course_version_id: int
    term: str
    grade_status: str  # passed / failed / in_progress / unknown
    original_half_credits: int = Field(ge=1)


class RecognitionRequestIn(BaseModel):
    resolution_id: int
    # the submitted records (by version id) the student wants counted as the
    # resolution's explicit source set; a half-complete group stays waiting
    record_version_ids: list[int]


class ApplicationIn(BaseModel):
    student_id: int
    day: int = 0
    note: str | None = None
    records: list[TranscriptRecordIn] = Field(min_length=1)
    requests: list[RecognitionRequestIn] = Field(min_length=1)


class AuthenticityIn(BaseModel):
    record_id: int
    verified: bool
    note: str | None = None
    day: int = 0


class RecognitionDecisionIn(BaseModel):
    recognition_id: int
    approve: bool
    note: str | None = None
    day: int = 0


class ApplicationWithdrawIn(BaseModel):
    application_id: int
    note: str | None = None
    day: int = 0


class VersionFreezeIn(BaseModel):
    course_version_id: int
    note: str
    day: int = 0


class ExternalGradeCorrectIn(BaseModel):
    record_id: int
    new_status: str
    note: str | None = None
    day: int = 0


class CorrectionResolveIn(BaseModel):
    case_id: int
    uphold: bool  # True = basis still valid, keep; False = recognition fails
    note: str | None = None
    day: int = 0
