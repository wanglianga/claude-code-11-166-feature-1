"""Idempotent demo seed: fictional departments, local accounts, one program
with a controlled requirement tree, and grade facts covering every scenario
the task asks to be demonstrable."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import Base, engine
from .models import (
    ClassificationCandidate,
    Course,
    Department,
    ExternalApplication,
    ExternalCourseVersion,
    ExternalRecognition,
    ExternalRecognitionRecordUse,
    ExternalRecognitionResolution,
    ExternalResolutionItem,
    ExternalSchool,
    ExternalTranscriptRecord,
    GradeFact,
    Program,
    RequirementNode,
    Substitution,
    User,
)


def init_db() -> None:
    Base.metadata.create_all(engine)
    from .database import SessionLocal
    db = SessionLocal()
    try:
        if db.scalars(select(User)).first() is not None:
            return
        _seed(db)
        db.commit()
    finally:
        db.close()


def _add_grade(db, student_id, code, status, half, attempt, term, day, note=None):
    db.add(GradeFact(
        student_id=student_id, course_code=code, status=status,
        half_credits=half, attempt=attempt, term=term,
        recorded_day=day, note=note,
    ))


def _seed(db: Session) -> None:
    # --------------------------------------------------------------- departments
    d1 = Department(code="FICT", name="虚构智能科学与技术学院")
    d2 = Department(code="FHUM", name="虚构人文与通识学院")
    db.add_all([d1, d2])
    db.flush()

    # --------------------------------------------------------------- courses
    courses = [
        Course(code="X101", name="跨学科方法论", half_credits=6, department_id=d1.id),
        Course(code="Y102", name="数理基础", half_credits=6, department_id=d1.id),
        Course(code="Z103", name="前沿专题研讨", half_credits=6, department_id=d1.id),
        Course(code="H050", name="人文工坊（半学分）", half_credits=1, department_id=d2.id),
        Course(code="H051", name="科技伦理研讨（半学分）", half_credits=1, department_id=d2.id),
        Course(code="H052", name="学术写作（半学分）", half_credits=1, department_id=d2.id),
        Course(code="R201", name="程序设计实践", half_credits=6, department_id=d1.id),
        # 同名不同课号：两门“独立研究”互不等价
        Course(code="N301", name="独立研究", half_credits=4, department_id=d1.id),
        Course(code="N302", name="独立研究", half_credits=4, department_id=d2.id),
        Course(code="S401", name="校外实践学分课", half_credits=4, department_id=d1.id),
    ]
    db.add_all(courses)

    # --------------------------------------------------------------- program tree
    prog = Program(name="智能科技与人文交叉培养方案", version="2024版",
                   department_id=d1.id, active=True)
    db.add(prog)
    db.flush()

    def node(**kw):
        n = RequirementNode(program_id=prog.id, **kw)
        db.add(n)
        db.flush()
        return n

    root = node(code="ROOT", title="毕业要求总纲", node_type="all", sort_order=0)
    foundation = node(code="FOUNDATION", title="基础必修（至少3学分）",
                      node_type="credits", min_half_credits=6,
                      parent_id=root.id, sort_order=1)
    f_leaf = node(code="FOUNDATION_LEAF", title="基础课认可叶子（允许 X101、Y102）",
                  node_type="leaf", allowed_course_codes="X101,Y102",
                  parent_id=foundation.id, sort_order=0)
    elective = node(code="ELECTIVE", title="选修（至少3学分）",
                    node_type="credits", min_half_credits=6,
                    parent_id=root.id, sort_order=2)
    e_leaf = node(code="ELECTIVE_LEAF", title="选修课认可叶子（允许 X101、Z103）",
                  node_type="leaf", allowed_course_codes="X101,Z103",
                  parent_id=elective.id, sort_order=0)
    atleast = node(code="AT_LEAST", title="至少完成1个子组（叶子直接挂在该节点下）",
                   node_type="at_least", min_groups=1,
                   parent_id=root.id, sort_order=3)
    ga_leaf = node(code="GROUP_A_LEAF", title="子组A叶子（允许 H050、H052 半学分课）",
                   node_type="leaf", allowed_course_codes="H050,H052",
                   parent_id=atleast.id, sort_order=0)
    gb_leaf = node(code="GROUP_B_LEAF", title="子组B叶子（允许 H051、N301）",
                   node_type="leaf", allowed_course_codes="H051,N301",
                   parent_id=atleast.id, sort_order=1)
    # External (exchange) recognition subtree. Its leaves accept only synthetic
    # EXT- codes produced by approved external recognitions, never home courses.
    # It is an OPTIONAL branch (at_least 0): students without exchange study are
    # never blocked, while recognised external credits accumulate here.
    exchange = node(code="EXCHANGE", title="校外交流认定（无交流则免；有认定时累计）",
                    node_type="at_least", min_groups=0,
                    parent_id=root.id, sort_order=4)
    c_leaf = node(code="EXTERNAL_C_LEAF",
                  title="本校课程C认定叶子（仅接受 A+B 成组校外认定）",
                  node_type="leaf", allowed_course_codes=None,
                  parent_id=exchange.id, sort_order=0)
    quota_leaf = node(code="EXTERNAL_QUOTA_LEAF",
                      title="校外选修额度叶子（认成无具体课号的选修额度）",
                      node_type="leaf", allowed_course_codes=None,
                      parent_id=exchange.id, sort_order=1)

    # --------------------------------------------------------------- users
    linxiao = User(username="linxiao", password="123456", display_name="林晓（学生）",
                   role="student", department_id=d1.id, program_id=prog.id)
    wangmian = User(username="wangmian", password="123456", display_name="王勉（学生·边界案例）",
                    role="student", department_id=d1.id, program_id=prog.id)
    sudao = User(username="sudao", password="123456", display_name="苏辅导员",
                 role="counselor", department_id=d1.id)
    chen = User(username="chenadmin", password="123456", display_name="陈老师（学院管理员）",
                role="college_admin", department_id=d1.id)
    zhou = User(username="zhoufj", password="123456", display_name="周老师（基础审核员）",
                role="requirement_reviewer", department_id=d1.id,
                reviewer_node_id=foundation.id)
    wu = User(username="wuxx", password="123456", display_name="吴老师（选修审核员）",
              role="requirement_reviewer", department_id=d1.id,
              reviewer_node_id=elective.id)
    zheng = User(username="zhengjw", password="123456", display_name="郑老师（教务处）",
                 role="registrar", department_id=d1.id)
    sun = User(username="sunqt", password="123456", display_name="孙老师（子组审核员）",
               role="requirement_reviewer", department_id=d1.id,
               reviewer_node_id=atleast.id)
    # Exchange-student case owners + two experts that can contend for one quota.
    zhao = User(username="zhaojh", password="123456", display_name="赵佳慧（交换生·完整组合）",
                role="student", department_id=d1.id, program_id=prog.id)
    qian = User(username="qianmy", password="123456", display_name="钱沐阳（交换生·缺B待补）",
                role="student", department_id=d1.id, program_id=prog.id)
    libei = User(username="libei", password="123456", display_name="李贝（交换生·B成绩将更正）",
                 role="student", department_id=d1.id, program_id=prog.id)
    shen = User(username="shenke", password="123456", display_name="沈珂（交换生·同源重复申请）",
                role="student", department_id=d1.id, program_id=prog.id)
    he = User(username="hezr", password="123456", display_name="何老师（校外认定专家）",
              role="requirement_reviewer", department_id=d1.id,
              reviewer_node_id=exchange.id)
    lv = User(username="lvms", password="123456", display_name="吕老师（跨岗认定专家）",
              role="requirement_reviewer", department_id=d1.id,
              reviewer_node_id=root.id)
    db.add_all([linxiao, wangmian, sudao, chen, zhou, wu, zheng, sun,
                zhao, qian, libei, shen, he, lv])
    db.flush()

    # --------------------------------------------------------------- grade facts
    # Main scenario (the task's X/Y/Z example): X & Y passed on day 0, Z in progress.
    _add_grade(db, linxiao.id, "X101", "passed", 6, 1, "2025-2", 0)
    _add_grade(db, linxiao.id, "Y102", "passed", 6, 1, "2025-2", 0)
    _add_grade(db, linxiao.id, "Z103", "in_progress", 6, 1, "2026-1", 0)
    # unknown-status fact to show the fourth grade state
    _add_grade(db, linxiao.id, "H050", "unknown", 1, 1, "2025-1", 0,
               note="成绩尚未录入，状态未知")
    # one passed half-credit course so the at_least group can be satisfied
    _add_grade(db, linxiao.id, "H051", "passed", 1, 1, "2025-1", 0)

    # Edge-case student: half credits, repeat (one effective pass), same-name
    # different codes, failed/unknown states.
    _add_grade(db, wangmian.id, "H050", "passed", 1, 1, "2025-1", 0)
    _add_grade(db, wangmian.id, "H052", "passed", 1, 1, "2025-1", 0)
    _add_grade(db, wangmian.id, "H051", "passed", 1, 1, "2025-1", 0)
    _add_grade(db, wangmian.id, "Z103", "passed", 6, 1, "2025-2", 1)
    _add_grade(db, wangmian.id, "R201", "failed", 6, 1, "2025-1", 0,
               note="第一次重修前未通过")
    _add_grade(db, wangmian.id, "R201", "passed", 6, 2, "2025-2", 1,
               note="重修后有效通过，按方案只计一次")
    _add_grade(db, wangmian.id, "N301", "passed", 4, 1, "2025-2", 1)
    _add_grade(db, wangmian.id, "N302", "passed", 4, 1, "2025-2", 1,
               note="与 N301 同名但课号不同，不能按名字近似放行")
    _add_grade(db, wangmian.id, "S401", "passed", 4, 1, "2025-2", 1)
    _add_grade(db, wangmian.id, "X101", "in_progress", 6, 1, "2026-1", 2,
               note="在修不计为已得")

    # Per-student approved substitutions for the edge-case student. S401 alone
    # is only 2 credits, so R201 (the repeated-then-passed course) is also
    # approved to reach the 3-credit foundation threshold.
    db.add_all([
        Substitution(
            student_id=wangmian.id, program_id=prog.id,
            target_node_code="FOUNDATION_LEAF", source_course_code="S401",
            status="approved", created_day=1,
            reason="校外实践经学院批准替代基础课叶子（仅对本生、本方案有效）",
        ),
        Substitution(
            student_id=wangmian.id, program_id=prog.id,
            target_node_code="FOUNDATION_LEAF", source_course_code="R201",
            status="approved", created_day=1,
            reason="重修有效通过的实践课经批准计入基础课叶子",
        ),
    ])

    # --------------------------------------------------------------- external recognition
    # Two source schools. Same source course code at the second school is a
    # different organisation; a syllabus freeze at school 1 never touches it.
    s1 = ExternalSchool(code="POLY1", name="虚构滨海理工学院（交流校一）")
    s2 = ExternalSchool(code="POLY2", name="虚构滨湖理工学院（交流校二·同名他校）")
    db.add_all([s1, s2])
    db.flush()

    def ext_version(school, code, name, ver, half):
        row = ExternalCourseVersion(
            school_id=school.id, source_course_code=code,
            source_course_name=name, syllabus_version=ver, half_credits=half,
        )
        db.add(row)
        db.flush()
        return row

    v_a = ext_version(s1, "EXT-A101", "交流数学基础A", "2023版", 4)   # 2 credits
    v_b = ext_version(s1, "EXT-B202", "交流工程综合B", "2023版", 4)   # 2 credits
    v_d = ext_version(s1, "EXT-D303", "交流人文通识D", "2022版", 2)   # 1 credit
    v_b2 = ext_version(s2, "EXT-B202", "交流工程综合B（他校）", "2023版", 4)

    # Shared content resolutions (one expert review each, no student attached).
    r_c = ExternalRecognitionResolution(
        program_id=prog.id, target_kind="home_course",
        target_node_code="EXTERNAL_C_LEAF",
        target_title="本校课程C（3学分）",
        granted_half_credits=6, required_source_half_credits=8,
        expert_id=chen.id, created_day=0,
        expert_note="A(2)+B(2) 同版共同涵盖 C 的内容；单独 A 不够；只批 3 本校学分",
    )
    r_q = ExternalRecognitionResolution(
        program_id=prog.id, target_kind="elective_quota",
        target_node_code="EXTERNAL_QUOTA_LEAF",
        target_title="校外选修额度（无具体本校课号，1学分）",
        granted_half_credits=2, required_source_half_credits=2,
        expert_id=chen.id, created_day=0,
        expert_note="D 可认成无具体课号的选修额度，仅 1 学分",
    )
    db.add_all([r_c, r_q])
    db.flush()
    for v in (v_a, v_b):
        db.add(ExternalResolutionItem(resolution_id=r_c.id,
                                      external_course_version_id=v.id))
    db.add(ExternalResolutionItem(resolution_id=r_q.id,
                                  external_course_version_id=v_d.id))
    db.flush()

    def transcript(app, version, status, half, term="2025-1", verified=False,
                   note=None):
        rec = ExternalTranscriptRecord(
            application_id=app.id, external_course_version_id=version.id,
            term=term, grade_status=status, original_half_credits=half,
            authenticity_status="verified" if verified else "unverified",
            authenticity_by=he.id if verified else None,
            authenticity_day=0 if verified else None,
            authenticity_note=note,
        )
        db.add(rec)
        db.flush()
        return rec

    def recognition(app, resolution, uses, status="pending", note=None):
        rec = ExternalRecognition(
            application_id=app.id, student_id=app.student_id,
            program_id=prog.id, resolution_id=resolution.id,
            target_kind=resolution.target_kind,
            target_node_code=resolution.target_node_code,
            target_title=resolution.target_title,
            granted_half_credits=resolution.granted_half_credits,
            status=status, reviewer_id=he.id if status == "approved" else None,
            reviewed_day=0 if status == "approved" else None,
            review_note=note,
        )
        db.add(rec)
        db.flush()
        for record in uses:
            # Only an approved recognition occupies quota; pending items wait.
            db.add(ExternalRecognitionRecordUse(
                recognition_id=rec.id, transcript_record_id=record.id,
                released=(status != "approved")))
        db.flush()
        return rec

    # 1) zhaojh: complete A+B group, independently verified and approved.
    #    Source 4 credits vs granted 3 -> the extra 1 is shown as non-counted.
    #    Home grades let the demo run a full confirmed formal pre-audit that
    #    adopts the external recognition alongside home courses.
    _add_grade(db, zhao.id, "X101", "passed", 6, 1, "2025-2", 0)
    _add_grade(db, zhao.id, "Y102", "passed", 6, 1, "2025-2", 0)
    _add_grade(db, zhao.id, "H051", "passed", 1, 1, "2025-1", 0)
    app_z = ExternalApplication(
        student_id=zhao.id, program_id=prog.id, status="approved",
        submitted_by=zhao.id, submitted_day=0, decided_by=he.id, decided_day=0,
    )
    db.add(app_z)
    db.flush()
    z_a = transcript(app_z, v_a, "passed", 4, verified=True,
                     note="本人成绩单结构化条目核对一致")
    z_b = transcript(app_z, v_b, "passed", 4, verified=True,
                     note="本人成绩单结构化条目核对一致")
    recognition(app_z, r_c, [z_a, z_b], status="approved",
                note="三层通过：内容等价（共用决议）、本人 A/B 均有效通过且真实性已核实、"
                     "额度首次使用；仅认 C 的 3 学分，来源余 1 学分不计入")
    z_d = transcript(app_z, v_d, "passed", 2, verified=True)
    recognition(app_z, r_q, [z_d], status="approved",
                note="D 认作无课号选修额度 1 学分")

    # 2) qianmy: only A submitted — the B half of the group is missing, so the
    #    recognition must stay waiting regardless of other students passing.
    app_q = ExternalApplication(
        student_id=qian.id, program_id=prog.id, status="waiting_material",
        submitted_by=qian.id, submitted_day=0,
    )
    db.add(app_q)
    db.flush()
    q_a = transcript(app_q, v_a, "passed", 4, verified=True)
    recognition(app_q, r_c, [q_a], status="waiting_material",
                note="组合只齐一半：缺 EXT-B202@2023版，待补 B 成绩后重审")

    # 3) libei: complete group approved now; the demo corrects B to failed later.
    #    Home grades allow a confirmed formal pre-audit before the correction.
    _add_grade(db, libei.id, "X101", "passed", 6, 1, "2025-2", 0)
    _add_grade(db, libei.id, "Y102", "passed", 6, 1, "2025-2", 0)
    _add_grade(db, libei.id, "H051", "passed", 1, 1, "2025-1", 0)
    app_l = ExternalApplication(
        student_id=libei.id, program_id=prog.id, status="approved",
        submitted_by=libei.id, submitted_day=0, decided_by=he.id, decided_day=0,
    )
    db.add(app_l)
    db.flush()
    l_a = transcript(app_l, v_a, "passed", 4, verified=True)
    l_b = transcript(app_l, v_b, "passed", 4, verified=True,
                     note="将在来源更正流程中被改为未通过，原记录保留")
    recognition(app_l, r_c, [l_a, l_b], status="approved",
                note="批准时依据本人有效通过；来源更正须另开更正案件")

    # 4) shenke: first application approved and occupying the quota; a second
    #    application re-uses the same source versions and must never be able to
    #    spend the same pass fact again. The second request also tries to lean
    #    on the shared resolution with only A — a case-specific stretch the
    #    generic table is explicitly not allowed to absorb.
    app_s1 = ExternalApplication(
        student_id=shen.id, program_id=prog.id, status="approved",
        submitted_by=shen.id, submitted_day=0, decided_by=he.id, decided_day=0,
    )
    db.add(app_s1)
    db.flush()
    s_a = transcript(app_s1, v_a, "passed", 4, verified=True)
    s_b = transcript(app_s1, v_b, "passed", 4, verified=True)
    recognition(app_s1, r_c, [s_a, s_b], status="approved",
                note="首次申请，额度占用中")
    app_s2 = ExternalApplication(
        student_id=shen.id, program_id=prog.id, status="under_review",
        submitted_by=shen.id, submitted_day=1,
        note="同源课重复申请，并试图只凭 A 走通用决议（个案例外）",
    )
    db.add(app_s2)
    db.flush()
    s_a2 = transcript(app_s2, v_a, "passed", 4)
    s_b2 = transcript(app_s2, v_b, "passed", 4)
    dup_full = recognition(app_s2, r_c, [s_a2, s_b2], status="pending")
    # A separate re-submitted transcript row for the case-specific half-group
    # request; the version-level quota check still blocks it (the first
    # application occupies the A pass fact), and the generic resolution cannot
    # absorb the personal exception.
    s_a3 = transcript(app_s2, v_a, "passed", 4, term="2025-1",
                      note="重复提交的 A 成绩单条目，用于个案破格请求")
    recognition(app_s2, r_c, [s_a3], status="pending",
                note="只交 A 的个案请求：通用决议不含个人许可，不能破格")
    # mark the half-group attempt so reviewers see both pending items
    dup_full.review_note = "同源版本额度已被首次认定占用，重复申请待拦截演示"
