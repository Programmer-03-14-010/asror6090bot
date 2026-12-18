"""OMR regressiya testlari (sintetik rasmlar). Real telefon suratlari uchun scripts/evaluate_omr.py."""
import shutil
import unittest

import numpy as np

from omr.config import OMRConfig
from omr.id_reader import luhn_check_digit, luhn_valid
from omr.ocr_name import compare_names, make_engine
from omr.pipeline import preview_frame, scan_image
from omr.synthetic import camera_shot, default_template, fill_sheet, random_answers, render_blank

HAVE_PDF = shutil.which("pdftoppm") is not None
SID = "1234"            # 4 xonali o'quvchi ID (nazorat raqamisiz)


@unittest.skipUnless(HAVE_PDF, "pdftoppm kerak")
class OMRTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tpl = default_template()
        cls.blank = render_blank(cls.tpl)

    def scan(self, specs, sid=SID, tid="0042", name="", **cam):
        sheet = fill_sheet(self.blank, specs, sid, tid, name, seed=cam.pop("fseed", 3))
        return scan_image(camera_shot(sheet, **cam))

    def check_exact(self, specs, out):
        self.assertTrue(out.valid, out.invalid_reasons)
        for i, sp in enumerate(specs):
            a = out.answers[i]
            if sp is None:
                self.assertEqual(a.status, "BLANK", i + 1)
            else:
                self.assertEqual((a.status, a.answer), ("ANSWERED", sp), i + 1)

    def test_all_random_and_id(self):
        specs = random_answers(90, 1, 0.05)
        out = self.scan(specs)
        self.check_exact(specs, out)
        self.assertEqual((out.student_id.value, out.test_id.value), (SID, "0042"))

    def test_all_correct_and_all_wrong_patterns(self):
        for letter in "AD":
            specs = [letter] * 90
            self.check_exact(specs, self.scan(specs))

    def test_no_marks_is_blank(self):
        out = self.scan([None] * 90)
        self.check_exact([None] * 90, out)

    def test_double_mark(self):
        specs = ["A"] * 90
        specs[4] = ("multi", "AB")
        out = self.scan(specs)
        self.assertEqual(out.answers[4].status, "MULTIPLE_MARK")
        self.assertIsNone(out.answers[4].answer)
        self.assertEqual(out.answers[5].answer, "A")

    def test_light_mark_is_uncertain_not_guessed(self):
        specs = ["B"] * 90
        specs[9] = ("light", "C", 195)
        out = self.scan(specs)
        self.assertIn(out.answers[9].status, ("UNCERTAIN", "BLANK"))
        self.assertIsNone(out.answers[9].answer)
        self.assertEqual(out.answers[9].status, "UNCERTAIN")

    def test_partial_mark(self):
        specs = ["B"] * 90
        specs[0] = ("partial", "A", 0.3)
        out = self.scan(specs)
        self.assertEqual(out.answers[0].status, "UNCERTAIN")
        specs[1] = ("partial", "A", 0.75)
        self.assertEqual(self.scan(specs).answers[1].answer, "A")

    def test_erased_and_refilled(self):
        specs = ["D"] * 90
        specs[2] = ("erased", "A", "C")
        out = self.scan(specs)
        self.assertEqual((out.answers[2].status, out.answers[2].answer), ("ANSWERED", "C"))

    def test_pencil_and_blue_pen(self):
        specs = random_answers(90, 2)
        sheet = fill_sheet(self.blank, specs, SID, "0042", ink=95, seed=4)
        self.check_exact(specs, scan_image(camera_shot(sheet, seed=1)))
        sheet = fill_sheet(self.blank, specs, SID, "0042", ink=60, ink_color=(200, 70, 20), seed=4)
        self.check_exact(specs, scan_image(camera_shot(sheet, seed=1)))

    def test_skewed_rotated_tilted(self):
        specs = random_answers(90, 3)
        for cam in (dict(rot_deg=15, fill=0.74), dict(rot_deg=180), dict(rot_deg=90, fill=0.55),
                    dict(tilt=0.15, fill=0.85), dict(rot_deg=-8, tilt=-0.08)):
            self.check_exact(specs, self.scan(specs, **cam))

    def test_blurry_rejected_or_correct(self):
        specs = random_answers(90, 4)
        for b in (2, 6, 9):
            out = self.scan(specs, blur=b)
            if out.valid:   # o'qilgan bo'lsa -- xatosiz bo'lishi shart
                self.check_exact(specs, out)
            else:
                self.assertTrue(out.invalid_reasons)
        self.assertFalse(self.scan(specs, blur=9).valid)

    def test_uneven_light(self):
        specs = random_answers(90, 5)
        out = self.scan(specs, shadow=0.7, gradient=0.35)
        self.check_exact(specs, out)

    def test_cropped_corners_rejected(self):
        out = self.scan(random_answers(90, 6), shift=(0.08, 0.0), fill=0.97)
        self.assertFalse(out.valid)
        self.assertTrue(set(out.invalid_reasons) & {"CROPPED", "NO_SHEET"})

    def test_too_dark_and_overexposed(self):
        specs = random_answers(90, 7)
        self.assertIn("TOO_DARK", self.scan(specs, overexpose=0.3).invalid_reasons)
        self.assertIn("OVEREXPOSED", self.scan(specs, overexpose=2.2).invalid_reasons)

    def test_various_phone_cameras(self):
        specs = random_answers(90, 8)
        cams = [dict(frame=(1200, 1600), noise=6, jpeg_q=60), dict(frame=(3000, 4000), noise=2, jpeg_q=92),
                dict(frame=(2400, 3200), noise=10, jpeg_q=45, gamma=1.3), dict(frame=(4000, 3000), rot_deg=90, fill=0.88),
                dict(frame=(1600, 2100), noise=4, bg_color=(200, 200, 205))]
        for cam in cams:
            self.check_exact(specs, self.scan(specs, **cam))

    def test_id_misread_never_accepted(self):
        out = self.scan(random_answers(90, 9), sid="12?4")       # bitta ustun bo'yalmagan
        self.assertTrue(out.valid)
        self.assertIsNone(out.student_id.value)
        self.assertFalse(out.student_id.ok)
        specs = random_answers(90, 9)
        sheet = fill_sheet(self.blank, specs, SID, "0042", seed=3)
        # ID da bir ustunda ikkita belgi
        from omr.synthetic import _paint, DPI
        k = DPI / 25.4
        cc = self.tpl.digit_centers(self.tpl.student_id) / self.tpl.px_per_mm * k
        _paint(sheet, cc[2, 9, 0], cc[2, 9, 1], self.tpl.bubble_radius_mm * k, 35, np.random.default_rng(1))
        out = scan_image(camera_shot(sheet, seed=2))
        self.assertIsNone(out.student_id.value)

    def test_luhn_detects_single_digit_errors(self):
        # nazorat raqami ixtiyoriy (STUDENT_ID_CHECKSUM=1); uning funksiyasi saqlanib qoladi
        code = "12345" + luhn_check_digit("12345")
        for i in range(6):
            wrong = list(code)
            wrong[i] = str((int(wrong[i]) + 1) % 10)
            self.assertFalse(luhn_valid("".join(wrong)))

    def test_same_sheet_rescan_is_deterministic(self):
        specs = random_answers(90, 10)
        sheet = fill_sheet(self.blank, specs, SID, "0042", seed=3)
        a = scan_image(camera_shot(sheet, seed=1))
        b = scan_image(camera_shot(sheet, seed=2, rot_deg=-4))
        self.assertEqual([x.answer for x in a.answers], [x.answer for x in b.answers])

    def test_preview_guidance(self):
        sheet = fill_sheet(self.blank, [None] * 90, SID, "0042", seed=3)
        p = preview_frame(camera_shot(sheet, seed=1, frame=(900, 1200)))
        self.assertTrue(p["found"] and p["ready"], p)
        p2 = preview_frame(camera_shot(sheet, seed=1, frame=(900, 1200), fill=0.5))
        self.assertIn("TOO_FAR", p2["hints"])
        blank_frame = np.full((1200, 900, 3), 120, np.uint8)
        self.assertFalse(preview_frame(blank_frame)["found"])

    def test_ocr_name_printed(self):
        eng = make_engine("tesseract")
        if eng is None:
            self.skipTest("tesseract yo'q")
        out2 = scan_image(camera_shot(fill_sheet(self.blank, [None] * 90, SID, "0042", "ABDULLAXOJA BAHODIROV", seed=3), seed=1), ocr=eng)
        status, score = compare_names("Abdullaxo'ja Bahodirov", out2.name_text)
        self.assertIn(status, ("MATCH", "PARTIAL"), out2.name_text)


class NameTests(unittest.TestCase):
    def test_compare(self):
        self.assertEqual(compare_names("Abdullaxo'ja Bahodirov", "ABDULLAXOJA BAHODIROV")[0], "MATCH")
        self.assertEqual(compare_names("Abdullaxo'ja Bahodirov", "Bahodirov Abdullaxoja")[0], "MATCH")
        self.assertEqual(compare_names("Abdullaxo'ja Bahodirov", "Karim Valiyev")[0], "MISMATCH")
        self.assertEqual(compare_names("Abdullaxo'ja Bahodirov", "")[0], "UNREADABLE")
        self.assertEqual(compare_names("Абдуллахожа Баходиров", "abdullaxoja bahodirov")[0], "MATCH")


@unittest.skipUnless(HAVE_PDF, "pdftoppm kerak")
class OMR60Tests(unittest.TestCase):
    """60 talik titul: shablon, ID (4 xona) va 60 javob."""

    @classmethod
    def setUpClass(cls):
        cls.tpl = default_template(n_questions=60)
        cls.blank = render_blank(cls.tpl)

    def scan(self, specs, sid=SID, tid="0042", **cam):
        sheet = fill_sheet(self.blank, specs, sid, tid, "", tpl=self.tpl, seed=3)
        return scan_image(camera_shot(sheet, **cam), tpl=self.tpl)

    def test_template_geometry(self):
        self.assertEqual((self.tpl.n_questions, len(self.tpl.blocks), self.tpl.blocks[0].n_rows), (60, 3, 20))
        self.assertEqual(self.tpl.student_id.n_cols, 4)
        self.assertEqual(self.tpl.answer_centers().shape, (60, 4, 2))
        t90 = default_template(n_questions=90)
        self.assertEqual((t90.n_questions, t90.blocks[0].n_rows), (90, 30))
        self.assertEqual([m.__dict__ for m in t90.markers], [m.__dict__ for m in self.tpl.markers])  # markerlar bir xil
        with self.assertRaises(ValueError):
            default_template(n_questions=75)

    def test_random_answers_exact(self):
        specs = random_answers(60, 21, 0.05)
        out = self.scan(specs, seed=1)
        self.assertTrue(out.valid, out.invalid_reasons)
        self.assertEqual(len(out.answers), 60)
        self.assertEqual((out.student_id.value, out.test_id.value), (SID, "0042"))
        for i, sp in enumerate(specs):
            a = out.answers[i]
            if sp is None:
                self.assertEqual(a.status, "BLANK", i + 1)
            else:
                self.assertEqual((a.status, a.answer), ("ANSWERED", sp), i + 1)

    def test_rotated_and_lowres(self):
        specs = random_answers(60, 22, 0.05)
        for cam in (dict(rot_deg=15, fill=0.74), dict(rot_deg=180), dict(frame=(1200, 1600), noise=6, jpeg_q=60)):
            out = self.scan(specs, seed=2, **cam)
            self.assertTrue(out.valid, (cam, out.invalid_reasons))
            self.assertEqual([a.answer for a in out.answers], [sp for sp in specs])

    def test_id_misread_never_accepted(self):
        out = self.scan(random_answers(60, 9), sid="12?4")
        self.assertTrue(out.valid)
        self.assertIsNone(out.student_id.value)


if __name__ == "__main__":
    unittest.main()
