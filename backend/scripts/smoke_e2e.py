"""End-to-end smoke test against a running server (real HTTP, not TestClient).

Reproduces the headline X/Y/Z timeline on the candidate route:
  day 0  student proposes X & Y for foundation -> reviewer conditional approvals
  day 1  student re-requests Y->foundation, X->elective
  day 2  elective + subgroup reviewers approve; registrar confirms the whole
         allocation in one shot; double-occupation and in-progress attempts blocked

Usage: python scripts/smoke_e2e.py [base_url]
"""
from __future__ import annotations

import sys

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
PW = "123456"


def login(client: httpx.Client, username: str) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": PW})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['token']}"}


def main() -> None:
    with httpx.Client(base_url=BASE, timeout=10) as c:
        lin = login(c, "linxiao")
        found = login(c, "zhoufj")
        elec = login(c, "wuxx")
        sub = login(c, "sunqt")
        reg = login(c, "zhengjw")

        # The scenario asserts specific day-by-day states, so it requires a
        # freshly seeded database.
        existing = c.get(
            "/api/registrar/formal-reviews?student_id=1", headers=reg
        ).json()
        if existing:
            print("检测到既有正式预审，冒烟剧本需要干净数据库。")
            print("请重置：删除 SQLite 文件后重启后端（如 rm data/dev.db）。")
            sys.exit(2)

        # Day 0: X & Y candidates for the foundation leaf.
        for course in ("X101", "Y102"):
            r = c.post("/api/candidates", headers=lin, json={
                "student_id": 1, "node_code": "FOUNDATION_LEAF",
                "course_code": course, "day": 0,
            })
            r.raise_for_status()

        pending = c.get("/api/review/pending-candidates", headers=found).json()
        assert len(pending) == 2, pending
        for cand in pending:
            r = c.post("/api/review/decide", headers=found, json={
                "candidate_id": cand["id"], "approve": True,
                "note": "合基础条件", "day": 0,
            })
            r.raise_for_status()
        print("[day 0] 基础岗对 X101、Y102 形成有条件认可；无正式用途")

        state = c.get("/api/students/1/audit-state", headers=lin).json()
        assert state["formal_allocation"] == {}
        stages = c.get("/api/students/1/candidate-stages", headers=lin).json()
        assert all(s["stage"] == "有条件认可" for s in stages)

        # Day 1: X for the elective leaf.
        c.post("/api/candidates", headers=lin, json={
            "student_id": 1, "node_code": "ELECTIVE_LEAF",
            "course_code": "X101", "day": 1,
        }).raise_for_status()
        # Registrar blocked before elective approval exists.
        r = c.post("/api/registrar/formal-reviews", headers=reg, json={
            "student_id": 1, "day": 1,
            "allocation": [
                {"node_code": "FOUNDATION_LEAF", "course_codes": ["Y102"]},
                {"node_code": "ELECTIVE_LEAF", "course_codes": ["X101"]},
                {"node_code": "GROUP_B_LEAF", "course_codes": ["H051"]},
            ],
        })
        assert r.json()["review"]["status"] == "draft"
        assert any("有条件认可" in p for p in r.json()["problems"])
        print("[day 1] 选修岗未认可前，教务整份确认被拦截")

        # Day 2: elective reviewer approves X; subgroup reviewer approves H051.
        c.post("/api/candidates", headers=lin, json={
            "student_id": 1, "node_code": "GROUP_B_LEAF",
            "course_code": "H051", "day": 2,
        }).raise_for_status()
        for headers, node in ((elec, "ELECTIVE_LEAF"), (sub, "GROUP_B_LEAF")):
            cands = c.get("/api/review/pending-candidates", headers=headers).json()
            target = next(x for x in cands if x["node_code"] == node)
            c.post("/api/review/decide", headers=headers, json={
                "candidate_id": target["id"], "approve": True, "day": 2,
            }).raise_for_status()
        print("[day 2] 选修岗认可 X101、子组岗认可 H051")

        # Double occupation of X must fail.
        r = c.post("/api/registrar/formal-reviews", headers=reg, json={
            "student_id": 1, "day": 2,
            "allocation": [
                {"node_code": "FOUNDATION_LEAF", "course_codes": ["X101"]},
                {"node_code": "ELECTIVE_LEAF", "course_codes": ["X101"]},
                {"node_code": "GROUP_B_LEAF", "course_codes": ["H051"]},
            ],
        })
        assert any("只能出现一次" in p for p in r.json()["problems"])
        print("[day 2] 双岗位同时占 X101 被拦截（同一课程只能出现一次）")

        # In-progress Z cannot count.
        r = c.post("/api/registrar/formal-reviews", headers=reg, json={
            "student_id": 1, "day": 2,
            "allocation": [
                {"node_code": "FOUNDATION_LEAF", "course_codes": ["Y102"]},
                {"node_code": "ELECTIVE_LEAF", "course_codes": ["Z103"]},
                {"node_code": "GROUP_B_LEAF", "course_codes": ["H051"]},
            ],
        })
        assert any("在修" in p for p in r.json()["problems"])
        print("[day 2] 在修 Z103 计学分被拦截（在修不当已得）")

        # Valid whole allocation confirms.
        r = c.post("/api/registrar/formal-reviews", headers=reg, json={
            "student_id": 1, "day": 2,
            "allocation": [
                {"node_code": "FOUNDATION_LEAF", "course_codes": ["Y102"]},
                {"node_code": "ELECTIVE_LEAF", "course_codes": ["X101"]},
                {"node_code": "GROUP_B_LEAF", "course_codes": ["H051"]},
            ],
        })
        body = r.json()
        assert body["problems"] == [], body["problems"]
        assert body["review"]["status"] == "confirmed"
        print("[day 2] 整份分配正式确认：Y102→基础，X101→选修，H051→子组B")

        state = c.get("/api/students/1/audit-state", headers=lin).json()
        assert state["formal_allocation"]["ELECTIVE_LEAF"] == ["X101"]
        logs = c.get("/api/audit-logs", headers=lin, params={"student_id": 1}).json()
        actions = {l["action"] for l in logs}
        assert {"submit_candidate", "conditional_approve",
                "formal_review_confirmed"} <= actions
        print(f"[timeline] 办理记录 {len(logs)} 条，动作：{sorted(actions)}")

        # --------------------------------------------------------------- #
        # External (exchange) credit recognition on the shared-resolution route
        # --------------------------------------------------------------- #
        zhao_h = login(c, "zhaojh")
        qian_h = login(c, "qianmy")
        shen_h = login(c, "shenke")
        he_h = login(c, "hezr")
        college_h = login(c, "chenadmin")
        counselor_h = login(c, "sudao")
        users = c.get("/api/users", headers=reg).json()
        uid = {u["username"]: u["id"] for u in users}
        zhao, qian, shen = uid["zhaojh"], uid["qianmy"], uid["shenke"]

        stats = c.get("/api/external/workload", headers=college_h).json()
        assert stats["formula"]["shared_route_20"] == 130
        assert stats["formula"]["per_case_route_20"] == 700
        print(f"[external] 工作量：共用 {stats['formula']['shared_route_20']} 分钟 "
              f"vs 逐人全审 {stats['formula']['per_case_route_20']} 分钟")

        # Granted home credits only; the extra source credit is shown, not counted.
        zhao_recs = c.get(f"/api/external/recognitions?student_id={zhao}",
                          headers=zhao_h).json()
        c_rec = next(r for r in zhao_recs if r["target_node_code"] == "EXTERNAL_C_LEAF")
        assert c_rec["status"] == "approved"
        assert (c_rec["source_half_credits"], c_rec["granted_half_credits"],
                c_rec["surplus_half_credits"]) == (8, 6, 2)
        assert "不予计入" in c_rec["surplus_reason"]
        print("[external] A+B 来源4学分只认 C 的3学分，余1学分显示不予计入")

        # Home conditional approvals so a whole formal review can confirm.
        for node, course, h in (
            ("FOUNDATION_LEAF", "Y102", found),
            ("ELECTIVE_LEAF", "X101", elec),
            ("GROUP_B_LEAF", "H051", sub),
        ):
            cid = c.post("/api/candidates", headers=counselor_h, json={
                "student_id": zhao, "node_code": node,
                "course_code": course, "day": 3,
            }).json()["id"]
            c.post("/api/review/decide", headers=h, json={
                "candidate_id": cid, "approve": True, "day": 3,
            }).raise_for_status()
        rec_ids = [r["id"] for r in zhao_recs if r["status"] == "approved"]
        r = c.post("/api/registrar/formal-reviews", headers=reg, json={
            "student_id": zhao, "day": 3,
            "allocation": [
                {"node_code": "FOUNDATION_LEAF", "course_codes": ["Y102"]},
                {"node_code": "ELECTIVE_LEAF", "course_codes": ["X101"]},
                {"node_code": "GROUP_B_LEAF", "course_codes": ["H051"]},
            ],
            "recognition_ids": rec_ids,
        })
        body = r.json()
        assert body["problems"] == [], body["problems"]
        ext_usage = [u for u in c.get(
            f"/api/registrar/formal-reviews/{body['review']['id']}",
            headers=reg).json()["usages"] if u["course_code"].startswith("EXT-")]
        assert {u["half_credits"] for u in ext_usage} == {6, 2}
        print("[external] 正式整审纳入校外认定：C 计3学分、选修额度计1学分（非来源4+3=7）")

        # An adopted application cannot be withdrawn/washed back to reusable quota.
        zhao_app = next(a for a in c.get(
            f"/api/external/applications?student_id={zhao}", headers=zhao_h).json()
            if a["status"] == "approved")
        r = c.post("/api/external/applications/withdraw", headers=zhao_h, json={
            "application_id": zhao_app["id"], "day": 4})
        assert r.status_code == 400 and "更正案件" in r.json()["detail"]
        print("[external] 已计入正式预审的申请拒绝直接撤回删除")

        # Half-complete group keeps waiting even though other students passed.
        q_wait = next(r for r in c.get(
            f"/api/external/recognitions?student_id={qian}", headers=he_h).json()
            if r["status"] == "waiting_material")
        r = c.post("/api/external/recognitions/decide", headers=he_h, json={
            "recognition_id": q_wait["id"], "approve": True, "day": 4}).json()
        assert r["status"] == "waiting_material"
        assert any("EXT-B202" in p and "缺少" in p for p in r["problems"])
        print("[external] 缺 B 成绩者仍待补，不因其余学生通过而齐")

        # Re-application of the same source version cannot spend the quota twice.
        s_app = next(a for a in c.get(
            f"/api/external/applications?student_id={shen}", headers=he_h).json()
            if a["status"] == "under_review")
        for rec in s_app["recognitions"]:
            if rec["status"] != "pending":
                continue
            out = c.post("/api/external/recognitions/decide", headers=he_h, json={
                "recognition_id": rec["id"], "approve": True, "day": 4}).json()
            assert out["status"] == "waiting_material"
            assert any(("占用" in p) or ("缺少" in p) for p in out["problems"])
        print("[external] 同源课重复申请与个案例外均被拦截，通用决议不变通用许可")

        # Syllabus mislabel: freeze the version, locate recognitions, spare the
        # same-named course at the other school.
        versions = {v["id"]: v for v in c.get(
            "/api/external/course-versions", headers=college_h).json()}
        b_poly1 = next(v for v in versions.values()
                       if v["school_code"] == "POLY1" and v["source_course_code"] == "EXT-B202")
        r = c.post("/api/external/course-versions/freeze", headers=college_h, json={
            "course_version_id": b_poly1["id"],
            "note": "来源确认 B 大纲版本标错", "day": 6}).json()
        assert r["frozen_resolution_ids"] and r["affected_recognition_ids"]
        after = c.get("/api/external/course-versions", headers=college_h).json()
        assert next(v for v in after if v["id"] == b_poly1["id"])["frozen"] is True
        assert all(v["frozen"] is False for v in after
                   if v["source_course_code"] == "EXT-B202" and v["school_code"] == "POLY2")
        cases = c.get("/api/external/correction-cases", headers=college_h).json()
        assert any(x["kind"] == "syllabus_mislabel" for x in cases)
        print(f"[external] 冻结 B 版本：定位 {len(r['affected_recognition_ids'])} 条个人认定、"
              f"暂停新预审；同名他校 B 不受影响")

        # Privacy: a student only traces their own source-fact chain.
        mine = c.get("/api/external/traceability", headers=zhao_h).json()
        assert mine and all(row["student_id"] == zhao for row in mine)
        print(f"[external] 追查链 {len(mine)} 条，学生仅见本人来源→学分去向")

    print("\nSMOKE E2E OK")


if __name__ == "__main__":
    main()
