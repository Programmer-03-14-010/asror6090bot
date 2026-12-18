import unittest
from datetime import datetime

from backend.services.export_builders import ResultRow, build_csv, build_pdf, build_xlsx
from backend.services.grading import grade
from backend.services.ranking import competition_ranks, stats


class GradingTests(unittest.TestCase):
    def test_all_correct(self):
        r = grade(["A"] * 90, ["ANSWERED"] * 90, ["A"] * 90)
        self.assertEqual((r.correct, r.incorrect, r.percent), (90, 0, 100.0))

    def test_all_wrong(self):
        r = grade(["A"] * 90, ["ANSWERED"] * 90, ["B"] * 90)
        self.assertEqual((r.correct, r.incorrect, r.percent), (0, 90, 0.0))

    def test_uncertain_not_counted_wrong(self):
        r = grade(["A"] * 90, ["UNCERTAIN"] * 2 + ["ANSWERED"] * 88, [None] * 2 + ["A"] * 88)
        self.assertEqual((r.correct, r.incorrect, r.uncertain), (88, 0, 2))
        self.assertFalse(r.resolved)

    def test_sum_invariant(self):
        st = ["ANSWERED", "BLANK", "MULTIPLE_MARK", "UNCERTAIN", "ANSWERED"]
        r = grade(list("ABCDA"), st, ["A", None, None, None, "B"])
        self.assertEqual(r.correct + r.incorrect + r.blank + r.multiple + r.uncertain, 5)

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            grade(["A"], ["WTF"], [None])

    def test_ranks_ties(self):
        self.assertEqual(competition_ranks([50, 60, 60, 40, 50]), [3, 1, 1, 5, 3])
        self.assertEqual(competition_ranks([]), [])

    def test_stats(self):
        s = stats([90, 45, 0])
        self.assertEqual((s["max"], s["min"], s["avg"]), (90, 0, 45.0))


class ExportTests(unittest.TestCase):
    rows = [ResultRow(i + 1, f"1000{i}0", "Abdullaxo'ja Bahodirov", 90 - i, i, 0, 0, round((90 - i) / .9, 2), "0042", datetime.now())
            for i in range(130)]

    def test_xlsx(self):
        import io
        from openpyxl import load_workbook
        ws = load_workbook(io.BytesIO(build_xlsx(self.rows))).active
        self.assertEqual([c.value for c in ws[1]][:3], ["O'rin", "O'quvchi ID", "Ism-familiya"])
        self.assertEqual(ws.max_row, 131)
        self.assertEqual(len([c for c in ws[1]]), 10)

    def test_csv(self):
        b = build_csv(self.rows)
        self.assertTrue(b.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(len(b.decode("utf-8-sig").strip().splitlines()), 131)

    def test_pdf(self):
        b = build_pdf(self.rows, "0042", "Matematika", stats([r.correct for r in self.rows]))
        self.assertTrue(b.startswith(b"%PDF"))
        self.assertGreater(len(b), 5000)


if __name__ == "__main__":
    unittest.main()
