"""External (exchange) credit recognition — end-to-end rule tests.

Ordering matters: the syllabus-freeze case pauses the shared C resolution, so
tests that still need an active resolution run before it.

Covers the task's headline scenarios:
  * three expert layers (content / personal pass / home-creditable amount);
  * one-course-to-one and many-courses-as-a-group-to-one recognition, plus
    elective quota without a concrete home course code;
  * a source pass fact's quota is never reused within one degree;
  * half-complete groups keep waiting even when other students passed;
  * granted home credits only — source surplus is shown, never auto-spilled;
  * two reviewers contending for one source quota: first approval wins;
  * withdrawal before adoption releases quota; after adoption a correction case
    is mandatory and the original file cannot be deleted;
  * grade correction to failed preserves the original file and expert reason;
  * syllabus mislabel freezes the shared basis, locates every personal
    recognition, opens correction cases and leaves the same-named other school
    untouched.
"""
from __future__ import annotations


def _versions(client, headers):
    # Key includes the school code: same source course code at another school
    # is a different object and must not overwrite this entry.
    return {v["school_code"] + "/" + v["source_course_code"] + "@" + v["syllabus_version"]: v
            for v in client.get("/api/external/course-versions", headers=headers).json()}


def _ver(client, headers, school, code, version):
    return _versions(client, headers)[f"{school}/{code}@{version}"]


def _resolutions(client, headers):
    return {r["target_title"]: r
            for r in client.get("/api/external/resolutions", headers=headers).json()}


def _recs(client, headers, student_id):
    return client.get(
        f"/api/external/recognitions?student_id={student_id}", headers=headers
    ).json()


def _apps(client, headers, student_id):
    return client.get(
        f"/api/external/applications?student_id={student_id}", headers=headers
    ).json()


def _id(client, auth, username):
    users = client.get("/api/users", headers=auth["counselor"]).json()
    return next(u["id"] for u in users if u["username"] == username)


def _home_approvals(client, auth, student):
    plan = [
        ("FOUNDATION_LEAF", "Y102", "found_reviewer"),
        ("ELECTIVE_LEAF", "X101", "elec_reviewer"),
        ("GROUP_B_LEAF", "H051", "sub_reviewer"),
    ]
    for node, course, reviewer in plan:
        r = client.post("/api/candidates", headers=auth["counselor"], json={
            "student_id": student, "node_code": node, "course_code": course, "day": 2,
        })
        cid = r.json()["id"]
        client.post("/api/review/decide", headers=auth[reviewer], json={
            "candidate_id": cid, "approve": True, "day": 2,
        }).raise_for_status()


# --------------------------------------------------------------------------- #
# 1. Shared content resolution structure
# --------------------------------------------------------------------------- #
def test_01_shared_resolution_is_content_only_and_holds_no_student(client, auth):
    college = auth["college"]
    resolutions = client.get("/api/external/resolutions", headers=college).json()
    c = next(r for r in resolutions if r["target_node_code"] == "EXTERNAL_C_LEAF")
    codes = {i["source_course_code"] for i in c["items"]}
    assert codes == {"EXT-A101", "EXT-B202"}
    assert c["granted_half_credits"] == 6           # only 3 home credits
    assert c["required_source_half_credits"] == 8   # group must total 4 source credits
    assert c["status"] == "active"
    assert "student_id" not in c                    # generic, never a personal permit


# --------------------------------------------------------------------------- #
# 2. Half-complete group keeps waiting regardless of other students
# --------------------------------------------------------------------------- #
def test_02_half_complete_group_keeps_waiting(client, auth, ids):
    qian = ids["qianmy"]
    waiting = [r for r in _recs(client, auth["expert_he"], qian)
               if r["status"] == "waiting_material"]
    assert waiting
    rid = waiting[0]["id"]
    r = client.post("/api/external/recognitions/decide", headers=auth["expert_he"], json={
        "recognition_id": rid, "approve": True, "day": 3,
    })
    assert r.json()["status"] == "waiting_material"
    assert any("EXT-B202" in p and "缺少" in p for p in r.json()["problems"])


# --------------------------------------------------------------------------- #
# 3. Re-application of the same source cannot reuse the quota
# --------------------------------------------------------------------------- #
def test_03_duplicate_application_cannot_reuse_source_quota(client, auth, ids):
    shen = ids["shenke"]
    second = next(a for a in _apps(client, auth["expert_he"], shen)
                  if a["status"] == "under_review")
    pending = [r for r in second["recognitions"] if r["status"] == "pending"]
    assert len(pending) == 2
    for rec in pending:
        body = client.post("/api/external/recognitions/decide",
                           headers=auth["expert_he"], json={
                               "recognition_id": rec["id"],
                               "approve": True, "day": 3,
                           }).json()
        assert body["status"] == "waiting_material"
        assert any(("占用" in p) or ("缺少" in p) for p in body["problems"])


# --------------------------------------------------------------------------- #
# 4. Surplus source credits are displayed as non-counted, never auto-spilled
# --------------------------------------------------------------------------- #
def test_04_surplus_source_credits_are_displayed_not_counted(client, auth, ids):
    zhao = ids["zhaojh"]
    c = next(r for r in _recs(client, auth["zhaojh"], zhao)
             if r["target_node_code"] == "EXTERNAL_C_LEAF")
    assert c["status"] == "approved"
    assert c["source_half_credits"] == 8
    assert c["granted_half_credits"] == 6
    assert c["surplus_half_credits"] == 2
    assert "不予计入" in c["surplus_reason"]


# --------------------------------------------------------------------------- #
# 5. Formal pre-audit adopts recognitions at granted credits only
# --------------------------------------------------------------------------- #
def test_05_formal_preaudit_adopts_recognition_granted_credits_only(client, auth, ids):
    zhao = ids["zhaojh"]
    _home_approvals(client, auth, zhao)
    rec_ids = [r["id"] for r in _recs(client, auth["registrar"], zhao)
               if r["status"] == "approved"]
    assert len(rec_ids) == 2
    body = client.post("/api/registrar/formal-reviews", headers=auth["registrar"], json={
        "student_id": zhao, "day": 3,
        "allocation": [
            {"node_code": "FOUNDATION_LEAF", "course_codes": ["Y102"]},
            {"node_code": "ELECTIVE_LEAF", "course_codes": ["X101"]},
            {"node_code": "GROUP_B_LEAF", "course_codes": ["H051"]},
        ],
        "recognition_ids": rec_ids,
    }).json()
    assert body["problems"] == [], body["problems"]
    assert body["review"]["status"] == "confirmed"
    detail = client.get(
        f"/api/registrar/formal-reviews/{body['review']['id']}",
        headers=auth["registrar"]).json()
    by_leaf = {u["node_code"]: u for u in detail["usages"]
               if u["course_code"].startswith("EXT-")}
    assert by_leaf["EXTERNAL_C_LEAF"]["half_credits"] == 6
    assert by_leaf["EXTERNAL_QUOTA_LEAF"]["half_credits"] == 2
    adopted = {r["id"]: r for r in _recs(client, auth["registrar"], zhao)}
    assert all(adopted[i]["formally_adopted"] for i in rec_ids)


# --------------------------------------------------------------------------- #
# 6. An adopted application cannot be withdrawn/washed back to reusable quota
# --------------------------------------------------------------------------- #
def test_06_adopted_application_cannot_be_withdrawn_and_washed(client, auth, ids):
    zhao = ids["zhaojh"]
    app_id = next(a["id"] for a in _apps(client, auth["zhaojh"], zhao)
                  if a["status"] == "approved")
    r = client.post("/api/external/applications/withdraw", headers=auth["zhaojh"], json={
        "application_id": app_id, "day": 4,
    })
    assert r.status_code == 400
    assert "正式预审" in r.json()["detail"] and "更正案件" in r.json()["detail"]


# --------------------------------------------------------------------------- #
# 7. Two reviewers contend for one source quota — first approval wins
# --------------------------------------------------------------------------- #
def test_07_two_reviewers_contend_first_approval_wins(client, auth, ids):
    qian = ids["qianmy"]
    versions = _versions(client, auth["counselor"])
    a, b = versions["POLY1/EXT-A101@2023版"], versions["POLY1/EXT-B202@2023版"]
    r = client.post("/api/external/applications", headers=auth["counselor"], json={
        "student_id": qian, "day": 8,
        "records": [
            {"external_course_version_id": a["id"], "term": "2025-1",
             "grade_status": "passed", "original_half_credits": 4},
            {"external_course_version_id": b["id"], "term": "2025-1",
             "grade_status": "passed", "original_half_credits": 4},
        ],
        "requests": [
            {"resolution_id": _resolutions(client, auth["counselor"])["本校课程C（3学分）"]["id"],
             "record_version_ids": [a["id"], b["id"]]},
            {"resolution_id": _resolutions(client, auth["counselor"])["本校课程C（3学分）"]["id"],
             "record_version_ids": [a["id"], b["id"]]},
        ],
    })
    app = client.get(f"/api/external/applications/{r.json()['application_id']}",
                     headers=auth["expert_he"]).json()
    for rid in [x["record_id"] for x in app["records"]]:
        client.post("/api/external/authenticity", headers=auth["expert_he"], json={
            "record_id": rid, "verified": True, "day": 8,
        }).raise_for_status()
    pending = sorted(x["id"] for x in app["recognitions"] if x["status"] == "pending")
    first, second = pending
    assert client.post("/api/external/recognitions/decide",
                       headers=auth["expert_he"], json={
                           "recognition_id": first, "approve": True, "day": 8,
                       }).json()["status"] == "approved"
    clash = client.post("/api/external/recognitions/decide",
                        headers=auth["expert_lv"], json={
                            "recognition_id": second, "approve": True, "day": 8,
                        }).json()
    assert clash["status"] == "waiting_material"
    assert any("占用" in p for p in clash["problems"])


# --------------------------------------------------------------------------- #
# 8. Withdrawing an un-adopted application releases the quota for re-use
# --------------------------------------------------------------------------- #
def test_08_withdraw_unadopted_application_releases_quota(client, auth, ids):
    qian = ids["qianmy"]
    d = _versions(client, auth["counselor"])["POLY1/EXT-D303@2022版"]
    quota_res = _resolutions(client, auth["counselor"])[
        "校外选修额度（无具体本校课号，1学分）"]["id"]

    def apply_and_approve(day):
        r = client.post("/api/external/applications", headers=auth["counselor"], json={
            "student_id": qian, "day": day,
            "records": [{"external_course_version_id": d["id"], "term": "2025-1",
                         "grade_status": "passed", "original_half_credits": 2}],
            "requests": [{"resolution_id": quota_res,
                          "record_version_ids": [d["id"]]}],
        })
        app = client.get(f"/api/external/applications/{r.json()['application_id']}",
                         headers=auth["expert_he"]).json()
        rec_id, record_id = app["recognitions"][0]["id"], app["records"][0]["record_id"]
        client.post("/api/external/authenticity", headers=auth["expert_he"], json={
            "record_id": record_id, "verified": True, "day": day,
        }).raise_for_status()
        return app["id"], rec_id, client.post(
            "/api/external/recognitions/decide", headers=auth["expert_he"], json={
                "recognition_id": rec_id, "approve": True, "day": day,
            }).json()

    app_id, _, first = apply_and_approve(9)
    assert first["status"] == "approved"
    r = client.post("/api/external/applications/withdraw", headers=auth["counselor"], json={
        "application_id": app_id, "day": 9,
    })
    assert r.json()["status"] == "withdrawn"
    _, _, second = apply_and_approve(10)
    assert second["status"] == "approved"   # quota was genuinely released


# --------------------------------------------------------------------------- #
# 9. Grade correction to failed: original file + expert reason preserved
# --------------------------------------------------------------------------- #
def test_09_grade_correction_to_failed_preserves_original(client, auth, ids):
    libei = ids["libei"]
    _home_approvals(client, auth, libei)
    app = next(a for a in _apps(client, auth["college"], libei)
               if a["status"] == "approved")
    rid = app["recognitions"][0]["id"]
    b_record = next(
        rec for rec in app["records"]
        if rec["record_id"] in [rr["record_id"] for rr in app["recognitions"][0]["records"]
                                if rr["source_course_code"] == "EXT-B202"]
    )
    # A confirmed formal pre-audit adopts the recognition first.
    review = client.post("/api/registrar/formal-reviews", headers=auth["registrar"], json={
        "student_id": libei, "day": 3,
        "allocation": [
            {"node_code": "FOUNDATION_LEAF", "course_codes": ["Y102"]},
            {"node_code": "ELECTIVE_LEAF", "course_codes": ["X101"]},
            {"node_code": "GROUP_B_LEAF", "course_codes": ["H051"]},
        ],
        "recognition_ids": [rid],
    }).json()
    assert review["problems"] == [], review["problems"]
    review_id = review["review"]["id"]

    r = client.post("/api/external/grades/correct", headers=auth["college"], json={
        "record_id": b_record["record_id"], "new_status": "failed",
        "note": "来源校复核：B 实际未通过", "day": 5,
    })
    assert r.status_code == 200
    assert r.json()["correction_case_ids"]
    new_id = r.json()["new_record_id"]
    all_records = [rec for a in _apps(client, auth["college"], libei)
                   for rec in a["records"]]
    old = next(x for x in all_records if x["record_id"] == b_record["record_id"])
    assert old["voided"] is True
    assert any(x["record_id"] == new_id and x["grade_status"] == "failed"
               and x["authenticity_status"] == "unverified" for x in all_records)
    rec = next(x for x in _recs(client, auth["college"], libei) if x["id"] == rid)
    assert rec["correction_case_id"] is not None
    assert "批准时依据" in (rec["review_note"] or "")
    rv = client.get(f"/api/registrar/formal-reviews/{review_id}",
                    headers=auth["registrar"]).json()
    assert rv["review"]["status"] == "issued_basis_void"
    assert any(u["course_code"].startswith("EXT-") for u in rv["usages"])


# --------------------------------------------------------------------------- #
# 10. Syllabus mislabel freezes basis, locates recognitions, spares other school
# --------------------------------------------------------------------------- #
def test_10_syllabus_freeze_locates_and_spares_other_school(client, auth, ids):
    college = auth["college"]
    b_poly1 = _versions(client, college)["POLY1/EXT-B202@2023版"]
    assert b_poly1["school_code"] == "POLY1"
    r = client.post("/api/external/course-versions/freeze", headers=college, json={
        "course_version_id": b_poly1["id"],
        "note": "来源确认 B 的 2023版 大纲版本标错", "day": 6,
    })
    affected = set(r.json()["affected_recognition_ids"])
    c_resolution = next(
        x for x in client.get("/api/external/resolutions", headers=college).json()
        if x["target_node_code"] == "EXTERNAL_C_LEAF"
    )
    recs = client.get("/api/external/recognitions", headers=college).json()
    # Every personal recognition referencing a resolution whose explicit
    # combination includes the frozen version is located — full groups and
    # half-complete requests alike.
    expected = {
        x["id"] for x in recs
        if x["resolution_id"] == c_resolution["id"]
        and x["status"] in ("approved", "corrected", "waiting_material", "pending")
    }
    assert affected == expected and affected
    assert r.json()["frozen_resolution_ids"] == [c_resolution["id"]]
    # The quota-only resolution (D) is unrelated and stays active.
    assert all(
        x["resolution_status"] == "active"
        for x in recs if x["target_kind"] == "elective_quota"
    )
    # New pre-reviews on the frozen resolution are paused.
    zhao = ids["zhaojh"]
    approved = next(x for x in _recs(client, college, zhao)
                    if x["target_node_code"] == "EXTERNAL_C_LEAF")
    blocked = client.post("/api/registrar/formal-reviews",
                          headers=auth["registrar"], json={
                              "student_id": zhao, "day": 6,
                              "allocation": [], "recognition_ids": [approved["id"]],
                          }).json()
    assert any("暂停" in p for p in blocked["problems"])
    # The same-named course at the other school is untouched.
    after = _versions(client, college)
    assert after["POLY1/EXT-B202@2023版"]["frozen"] is True
    other = [v for v in after.values()
             if v["source_course_code"] == "EXT-B202" and v["school_code"] == "POLY2"]
    assert other and other[0]["frozen"] is False


# --------------------------------------------------------------------------- #
# 11. Resolving the grade correction case: void frees quota, history retained
# --------------------------------------------------------------------------- #
def test_11_correction_case_void_frees_quota_keeps_history(client, auth, ids):
    college = auth["college"]
    grade_case = next(c for c in client.get(
        "/api/external/correction-cases", headers=college).json()
        if c["kind"] == "grade_correction")
    r = client.post("/api/external/correction-cases/resolve", headers=college, json={
        "case_id": grade_case["id"], "uphold": False,
        "note": "B 未通过，认定不成立，额度释放", "day": 7,
    })
    assert r.status_code == 200
    target_id = grade_case["recognition_ids"][0]
    target = next(x for x in _recs(client, college, ids["libei"])
                  if x["id"] == target_id)
    assert target["status"] == "voided"
    assert "批准时依据" in target["review_note"]
    assert "额度释放" in target["review_note"]


# --------------------------------------------------------------------------- #
# 12. Workload accounting follows the real task counts
# --------------------------------------------------------------------------- #
def test_12_workload_real_counts_and_shared_route_formula(client, auth):
    stats = client.get("/api/external/workload", headers=auth["college"]).json()
    assert stats["route"] == "shared_resolution"
    assert stats["formula"]["shared_route_20"] == 130
    assert stats["formula"]["per_case_route_20"] == 700
    assert stats["content_review_minutes"] == stats["content_reviews"] * 30
    assert (stats["total_minutes_spent"]
            == stats["content_review_minutes"] + stats["personal_check_minutes"])


# --------------------------------------------------------------------------- #
# 13. Privacy and end-to-end source-fact traceability
# --------------------------------------------------------------------------- #
def test_13_student_privacy_and_traceability(client, auth, ids):
    zhao, shen = ids["zhaojh"], ids["shenke"]
    mine = client.get("/api/external/traceability", headers=auth["zhaojh"]).json()
    assert mine and all(row["student_id"] == zhao for row in mine)
    other = client.get(f"/api/external/applications?student_id={shen}",
                       headers=auth["zhaojh"]).json()
    assert all(a["student_id"] == zhao for a in other)
    full = client.get("/api/external/traceability", headers=auth["registrar"]).json()
    adopted = [r for r in full if r["formal_review_id"] is not None]
    assert adopted
    for row in adopted:
        assert row["school_code"] and row["source_course_code"]
        assert row["granted_half_credits"] and row["target_title"]
