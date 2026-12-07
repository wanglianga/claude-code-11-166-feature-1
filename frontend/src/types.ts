export type Role =
  | 'student'
  | 'counselor'
  | 'college_admin'
  | 'requirement_reviewer'
  | 'registrar'

export interface User {
  id: number
  username: string
  display_name: string
  role: Role
  department_id: number | null
  reviewer_node_id: number | null
  program_id: number | null
}

export interface Course {
  id: number
  code: string
  name: string
  half_credits: number
}

export interface RequirementNode {
  id: number
  code: string
  title: string
  node_type: 'all' | 'at_least' | 'credits' | 'leaf'
  parent_id: number | null
  min_groups: number | null
  min_half_credits: number | null
  allowed_course_codes: string | null
  sort_order: number
}

export interface GradeFact {
  id: number
  student_id: number
  course_code: string
  status: 'passed' | 'failed' | 'in_progress' | 'unknown'
  half_credits: number
  attempt: number
  term: string
  recorded_day: number
  voided: boolean
  note: string | null
}

export interface Candidate {
  id: number
  student_id: number
  program_id: number
  node_code: string
  course_code: string
  status: string
  submitted_by: number
  submitted_day: number
  decided_day: number | null
  decision_note: string | null
}

export interface CandidateStage {
  candidate_id: number
  node_code: string
  course_code: string
  status: string
  stage: string
  next_step: string
  submitted_day: number
  decided_day: number | null
  note: string | null
}

export interface Approval {
  id: number
  student_id: number
  program_id: number
  node_code: string
  course_codes: string
  status: string
  reviewer_id: number
  created_day: number
  withdrawn_day: number | null
  note: string | null
}

export interface TreeNodeResult {
  code: string
  title: string
  node_type: string
  satisfied: boolean
  half_credits: number
  half_credit_gap: number | null
  reason: string
  exempted: boolean
  courses: string[]
  children: TreeNodeResult[]
  min_half_credits?: number | null
}

export interface FormalReview {
  id: number
  student_id: number
  program_id: number
  status: string
  created_day: number
  confirmed_day: number | null
  allocation_json: string | null
  result_note: string | null
  basis_voided_day: number | null
}

export interface CorrectionTodo {
  id: number
  student_id: number
  review_id: number | null
  kind: string
  detail: string
  status: string
  created_day: number
}

export interface Objection {
  id: number
  student_id: number
  review_id: number | null
  content: string
  status: string
  created_day: number
  answer: string | null
}

export interface AuditLog {
  id: number
  student_id: number | null
  actor_id: number
  day: number
  action: string
  detail: string
}

export interface Substitution {
  id: number
  student_id: number
  program_id: number
  target_node_code: string
  source_course_code: string
  status: string
  created_day: number
  revoked_day: number | null
  reason: string | null
}

export interface Exemption {
  id: number
  student_id: number
  program_id: number
  node_code: string
  status: string
  created_day: number
  revoked_day: number | null
  reason: string | null
}

export interface LeafInfo {
  code: string
  title: string
  allowed_codes: string[]
  substituted_codes: string[]
  approved_codes: string[]
}

export interface AuditState {
  student_id: number
  program_id: number
  passed_courses: { course_code: string; half_credits: number; attempt: number; term: string }[]
  in_progress_courses: string[]
  formal_allocation: Record<string, string[]>
  tree_results: TreeNodeResult[]
  leaves_info?: LeafInfo[]
  problems: string[]
  formal_reviews: FormalReview[]
  correction_todos: CorrectionTodo[]
  external_recognitions?: ExternalRecognitionDetail[]
}

// --------------------------------------------------------------------------- //
// External (exchange) credit recognition
// --------------------------------------------------------------------------- //
export interface ExternalSchool {
  id: number
  code: string
  name: string
}

export interface ExternalCourseVersion {
  id: number
  school_id: number
  school_code: string
  school_name: string
  source_course_code: string
  source_course_name: string
  syllabus_version: string
  half_credits: number
  frozen: boolean
  freeze_note: string | null
}

export interface ExternalResolution {
  id: number
  program_id: number
  target_kind: 'home_course' | 'elective_quota'
  target_node_code: string | null
  target_title: string
  granted_half_credits: number
  required_source_half_credits: number
  status: string
  expert_id: number
  created_day: number
  frozen_day: number | null
  freeze_note: string | null
  expert_note: string | null
  items: ExternalCourseVersion[]
}

export interface ExternalTranscriptRecordView {
  record_id: number
  external_course_version_id?: number
  school_code: string
  school_name: string
  source_course_code: string
  source_course_name: string
  syllabus_version: string
  term: string
  grade_status: string
  original_half_credits: number
  authenticity_status: string
  authenticity_note: string | null
  voided: boolean
  void_note: string | null
}

export interface ExternalRecognitionDetail {
  id: number
  application_id: number
  student_id: number
  resolution_id: number
  resolution_status: string | null
  target_kind: string
  target_node_code: string | null
  target_title: string
  granted_half_credits: number
  source_half_credits: number
  surplus_half_credits: number
  surplus_reason: string
  status: string
  review_note: string | null
  reviewed_day: number | null
  formally_adopted: boolean
  formal_review_id: number | null
  correction_case_id: number | null
  pseudo_code: string
  records: ExternalTranscriptRecordView[]
}

export interface ExternalApplicationView {
  id: number
  student_id: number
  program_id: number
  status: string
  submitted_by: number
  submitted_day: number
  decided_day: number | null
  note: string | null
  records: ExternalTranscriptRecordView[]
  recognitions: ExternalRecognitionDetail[]
}

export interface ExternalCorrectionCaseView {
  id: number
  kind: string
  affected_school_code: string
  affected_source_course_code: string
  affected_syllabus_version: string
  detail: string
  status: string
  created_day: number
  resolved_day: number | null
  resolved_note: string | null
  recognition_ids: number[]
}

export interface ExternalWorkload {
  route: string
  content_reviews: number
  content_review_minutes: number
  personal_checks_done: number
  personal_check_minutes: number
  pending_authenticity: number
  pending_recognitions: number
  open_correction_cases: number
  total_minutes_spent: number
  formula: { shared_route_20: number; per_case_route_20: number; content_minutes: number; personal_minutes: number }
}

export interface ExternalTraceRow {
  student_id: number
  school_code: string
  source_course_code: string
  syllabus_version: string
  term: string
  grade_status: string
  record_id: number
  recognition_id: number
  target_title: string
  target_node_code: string | null
  granted_half_credits: number
  status: string
  released: boolean
  formal_review_id: number | null
  correction_case_id: number | null
}
