"""End-to-end: FastAPI + SQLite + haqiqiy OMR worker. Ishga tushirish: python -m unittest tests.test_api -v"""
import shutil
import time
import unittest

import tests  # noqa: F401  (muhitni sozlaydi)

try:
    import cv2
    from fastapi.testclient import TestClient
    HAVE = shutil.which("pdftoppm") is not None
except Exception:      # pragma: no cover
    HAVE = False

if HAVE:
    from backend.initdata import sign_init_data
    from backend.main import app
    from omr.synthetic import camera_shot, fill_sheet, random_answers, render_blank
    from omr.template import default_template

TOKEN = "123456:TEST-TOKEN"
OWNER = 1001


def auth(uid, name="Test"):
    return {"Authorization": "tma " + sign_init_data({"id": uid, "first_name": name}, TOKEN)}


@unittest.skipUnless(HAVE, "fastapi/httpx/pdftoppm kerak")
class E2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = TestClient(app)
        cls.c = cls.ctx.__enter__()
        cls.adm = auth(OWNER, "Owner")

    @classmethod
    def tearDownClass(cls):
        cls.ctx.__exit__(None, None, None)

    # ---- yordamchilar ----
    def add_student(self, code, name="Sinov Oquvchi", phone=None):
        r = self.c.post("/api/admin/students", json={"full_name": name, "student_code": code, "phone": phone}, headers=self.adm)
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def make_test(self, code, n, key):
        c = self.c
        r = c.post("/api/admin/tests", json={"code": code, "name": "T", "n_questions": n, "answers": key}, headers=self.adm)
        self.assertEqual(r.status_code, 201, r.text)
        tid = r.json()["id"]
        self.assertEqual(c.post(f"/api/admin/tests/{tid}/confirm-key", headers=self.adm).status_code, 200)
        self.assertEqual(c.post(f"/api/admin/tests/{tid}/activate", headers=self.adm).status_code, 200)
        return tid

    def upload(self, test_code, n, key, student_code, wrong=0, seed=1, idem=None, uid=OWNER):
        ans = list(key)
        for i in range(wrong):
            ans[i] = "A" if key[i] != "A" else "B"
        tpl = default_template(n_questions=n)
        sheet = fill_sheet(render_blank(tpl), ans, student_code, test_code, "", tpl=tpl, seed=seed)
        ok, buf = cv2.imencode(".jpg", camera_shot(sheet, seed=seed + 1))
        h = {**auth(uid), "Idempotency-Key": idem or f"k{test_code}{student_code}{seed}"}
        return self.c.post("/api/scans", data={"test_code": test_code}, files={"file": ("a.jpg", buf.tobytes(), "image/jpeg")}, headers=h)

    def wait(self, sid):
        for _ in range(160):
            s = self.c.get(f"/api/scans/{sid}", headers=self.adm).json()
            if s["status"] not in ("QUEUED", "PROCESSING"):
                return s
            time.sleep(0.4)
        self.fail("skan tugamadi")

    # ---- kirish huquqlari ----
    def test_only_admins_can_use_api(self):
        c = self.c
        self.assertEqual(c.get("/api/me").status_code, 401)
        self.assertEqual(c.get("/api/me", headers={"Authorization": "tma x=1&hash=00"}).status_code, 401)
        for uid in (2002, 3003):
            for path in ("/api/me", "/api/admin/dashboard", "/api/admin/students", "/api/admin/admins", "/api/tests/lookup/0001"):
                self.assertEqual(c.get(path, headers=auth(uid)).status_code, 403, path)
            r = c.post("/api/admin/students", json={"full_name": "Hack Er", "student_code": "9998"}, headers=auth(uid))
            self.assertEqual(r.status_code, 403)
            r = c.post("/api/admin/admins", json={"telegram_id": uid}, headers=auth(uid))   # o'zini admin qila olmaydi
            self.assertEqual(r.status_code, 403)
        self.assertEqual(c.get("/api/me", headers=self.adm).json()["is_owner"], True)

    def test_oversized_body_rejected(self):
        r = self.c.post("/api/admin/students", content=b"x" * (1024 * 1024 + 10),
                        headers={**self.adm, "Content-Type": "application/json"})
        self.assertEqual(r.status_code, 413)

    def test_metrics_token(self):
        self.assertEqual(self.c.get("/metrics").status_code, 403)
        self.assertEqual(self.c.get("/metrics", headers={"x-metrics-token": "bad"}).status_code, 403)
        self.assertEqual(self.c.get("/metrics", headers={"x-metrics-token": "mt-secret"}).status_code, 200)

    # ---- admin boshqaruvi ----
    def test_admin_management(self):
        c = self.c
        a2 = auth(2101, "Second")
        self.assertEqual(c.get("/api/admin/dashboard", headers=a2).status_code, 403)
        self.assertEqual(c.post("/api/admin/admins", json={"telegram_id": 2101}, headers=self.adm).status_code, 201)
        self.assertEqual(c.post("/api/admin/admins", json={"telegram_id": 2101}, headers=self.adm).status_code, 409)   # takror
        self.assertEqual(c.post("/api/admin/admins", json={"telegram_id": OWNER}, headers=self.adm).status_code, 409)  # ega
        self.assertEqual(c.post("/api/admin/admins", json={"telegram_id": -5}, headers=self.adm).status_code, 422)
        self.assertEqual(c.get("/api/admin/dashboard", headers=a2).status_code, 200)       # yangi admin kira oladi
        # admin boshqa admin qo'sha oladi, lekin o'chira olmaydi
        self.assertEqual(c.post("/api/admin/admins", json={"telegram_id": 2102}, headers=a2).status_code, 201)
        self.assertEqual(c.delete("/api/admin/admins/2102", headers=a2).status_code, 403)
        self.assertEqual(c.delete(f"/api/admin/admins/{OWNER}", headers=self.adm).status_code, 403)   # egani o'chirib bo'lmaydi
        lst = c.get("/api/admin/admins", headers=a2).json()
        self.assertFalse(lst["can_remove"])
        self.assertEqual({a["telegram_id"] for a in lst["items"]} >= {OWNER, 2101, 2102}, True)
        # ega o'chiradi -- ruxsat darhol yo'qoladi
        self.assertEqual(c.delete("/api/admin/admins/2102", headers=self.adm).status_code, 200)
        self.assertEqual(c.get("/api/admin/dashboard", headers=auth(2102)).status_code, 403)
        self.assertEqual(c.delete("/api/admin/admins/2102", headers=self.adm).status_code, 404)
        self.assertEqual(c.post("/api/admin/admins", json={"telegram_id": 2102}, headers=self.adm).status_code, 201)   # qayta qo'shish
        acts = [a["action"] for a in c.get("/api/admin/audit?action=admin.", headers=self.adm).json()["items"]]
        self.assertIn("admin.add", acts)
        self.assertIn("admin.remove", acts)

    # ---- o'quvchilar: ID ni admin kiritadi ----
    def test_students_admin_entered_ids(self):
        c = self.c
        s = self.add_student("5001", "Ali Valiyev", "+998901234567")
        self.assertEqual(s["student_code"], "5001")
        for bad in ("123", "12345", "abcd", "0000"):
            r = c.post("/api/admin/students", json={"full_name": "Ali Valiyev", "student_code": bad}, headers=self.adm)
            self.assertEqual(r.status_code, 400, bad)
        r = c.post("/api/admin/students", json={"full_name": "Boshqa Odam", "student_code": "5001"}, headers=self.adm)
        self.assertEqual(r.status_code, 409)                                                # ID band
        r = c.patch(f"/api/admin/students/{s['id']}", json={"full_name": "Ali Vali", "student_code": "5002"}, headers=self.adm)
        self.assertEqual((r.status_code, r.json()["student_code"]), (200, "5002"))          # tarixi yo'q -- ID o'zgaradi
        r = c.patch(f"/api/admin/students/{s['id']}", json={"is_active": False}, headers=self.adm)
        self.assertFalse(r.json()["is_active"])
        chk = c.get("/api/admin/students/check-code/5002", headers=self.adm).json()
        self.assertEqual((chk["valid"], chk["available"]), (True, False))
        self.assertEqual(c.get("/api/admin/students/check-code/5003", headers=self.adm).json()["available"], True)
        r = c.get("/api/admin/students?q=%25", headers=self.adm)                           # LIKE belgisi qidiruvni buzmaydi
        self.assertEqual(r.json()["total"], 0)
        b = c.post("/api/admin/students/bulk", json={"rows": [
            {"student_code": "5101", "full_name": "Bir Ikki"}, {"student_code": "5101", "full_name": "Uch Tort"},
            {"student_code": "5002", "full_name": "Band Id"}, {"student_code": "51", "full_name": "Qisqa Id"}]}, headers=self.adm).json()
        self.assertEqual(b["created"], 1)
        self.assertEqual(len(b["errors"]), 3)

    # ---- to'liq oqim ----
    def test_full_flow_90(self):
        c = self.c
        self.add_student("6001", "Abdullaxoja Bahodirov")
        key = random_answers(90, 5)
        tid = self.make_test("0042", 90, key)
        self.assertEqual(c.get("/api/tests/lookup/0042", headers=self.adm).status_code, 200)
        r1 = self.upload("0042", 90, key, "6001", wrong=10, seed=1)
        self.assertEqual(r1.status_code, 202, r1.text)
        sid = r1.json()["scan_id"]
        self.assertEqual(self.upload("0042", 90, key, "6001", wrong=10, seed=1).json()["scan_id"], sid)   # bir xil rasm -- idempotent
        s = self.wait(sid)
        self.assertEqual(s["status"], "ACCEPTED", s)
        self.assertEqual((s["result"]["correct"], s["result"]["incorrect"]), (80, 10))
        self.assertFalse(s["result"]["key_visible"])
        # ikkinchi titul (boshqa surat) shu o'quvchi uchun -- JIM almashtirilmaydi, review'ga tushadi
        d = self.wait(self.upload("0042", 90, key, "6001", wrong=0, seed=7).json()["scan_id"])
        self.assertEqual(d["status"], "NEEDS_REVIEW", d)
        self.assertIn("DUPLICATE_RESULT", d["review_reasons"])
        res = c.get(f"/api/admin/tests/{tid}/results", headers=self.adm).json()
        self.assertEqual(res["items"][0]["correct"], 80)                                     # eski natija saqlanib turibdi
        ok = c.post(f"/api/admin/scans/{d['id']}/confirm", json={}, headers=self.adm)        # admin ongli ravishda tasdiqlaydi
        self.assertEqual(ok.status_code, 200, ok.text)
        res = c.get(f"/api/admin/tests/{tid}/results", headers=self.adm).json()
        self.assertEqual((len(res["items"]), res["items"][0]["correct"]), (1, 90))
        # bazada yo'q ID -- taxmin qilinmaydi, review
        u = self.wait(self.upload("0042", 90, key, "6999", seed=11).json()["scan_id"])
        self.assertEqual((u["status"], u["review_reasons"]), ("NEEDS_REVIEW", ["ID_NOT_FOUND"]))
        # faolsizlantirilgan o'quvchi
        st = self.add_student("6002", "Faol Emas")
        c.patch(f"/api/admin/students/{st['id']}", json={"is_active": False}, headers=self.adm)
        u2 = self.wait(self.upload("0042", 90, key, "6002", seed=13).json()["scan_id"])
        self.assertIn("STUDENT_INACTIVE", u2["review_reasons"])
        # ID ni tuzatib tasdiqlash
        c.post(f"/api/admin/scans/{u['id']}/reject", json={"note": "sinov"}, headers=self.adm)
        for sc in (u2,):
            c.post(f"/api/admin/scans/{sc['id']}/reject", json={"note": "sinov"}, headers=self.adm)
        fr = c.post(f"/api/admin/tests/{tid}/finalize", json={}, headers=self.adm)
        self.assertEqual(fr.status_code, 200, fr.text)
        res = c.get(f"/api/admin/tests/{tid}/results", headers=self.adm).json()
        self.assertEqual(res["items"][0]["rank"], 1)
        files = c.get(f"/api/admin/files?test_id={tid}", headers=self.adm).json()["items"]
        self.assertEqual({f["kind"] for f in files}, {"xlsx", "csv", "pdf"})
        for f in files:
            self.assertEqual(c.get(f"/api/admin/files/{f['id']}/download", headers=self.adm).status_code, 200)
        self.assertEqual(self.upload("0042", 90, key, "6001", seed=21).status_code, 409)       # yakunlangan testga skan yo'q

    def test_concurrent_scans_all_processed_once(self):
        """Ko'p skan bir vaqtda: ikki ishchi bitta skanni olmasligi va 'FAILED' bo'lmasligi kerak."""
        key = random_answers(90, 9)
        self.make_test("0077", 90, key)
        ids = []
        for i in range(6):
            self.add_student(f"70{i:02d}", f"Parallel Oquvchi{'abcdef'[i]}")
            ids.append(self.upload("0077", 90, key, f"70{i:02d}", wrong=i, seed=30 + i * 3).json()["scan_id"])
        out = [self.wait(i) for i in ids]
        self.assertEqual([o["status"] for o in out], ["ACCEPTED"] * 6, out)
        self.assertEqual([o["result"]["incorrect"] for o in out], list(range(6)))

    def test_60_flow(self):
        c = self.c
        self.add_student("8001", "Sinov Oltmishta")
        key = random_answers(60, 15)
        bad = c.post("/api/admin/tests", json={"code": "0061", "n_questions": 75}, headers=self.adm)
        self.assertEqual(bad.status_code, 422)
        tid = self.make_test("0060", 60, key)
        for n, ok in ((60, 200), (90, 200), (75, 400)):
            self.assertEqual(c.get(f"/api/admin/template.pdf?questions={n}", headers=self.adm).status_code, ok, n)
        s = self.wait(self.upload("0060", 60, key, "8001", wrong=5, seed=1).json()["scan_id"])
        self.assertEqual(s["status"], "ACCEPTED", s)
        self.assertEqual((s["result"]["total"], s["result"]["correct"], s["result"]["incorrect"]), (60, 55, 5))
        self.assertEqual(c.get(f"/api/admin/scans/{s['id']}/crop/60", headers=self.adm).status_code, 200)
        self.assertEqual(c.get(f"/api/admin/scans/{s['id']}/crop/61", headers=self.adm).status_code, 404)
        self.assertEqual(c.post(f"/api/admin/tests/{tid}/finalize", json={}, headers=self.adm).status_code, 200)


if __name__ == "__main__":
    unittest.main()
