"""O'quvchi ID (admin kiritadi) va test o'lchami (60/90) qoidalari."""
import unittest

from backend.services import tests_svc, users as users_svc
from backend.services.core import ApiError


class StudentCodeTests(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(users_svc.validate_student_code("0123"), "0123")
        self.assertEqual(users_svc.validate_student_code(" 9999 "), "9999")

    def test_invalid(self):
        for bad in ("", "123", "12345", "abcd", "0000", "12 3", "١٢٣٤", None, "12.5"):
            with self.assertRaises(ApiError, msg=repr(bad)):
                users_svc.validate_student_code(bad)

    def test_name_and_phone(self):
        self.assertEqual(users_svc.validate_full_name("  Ali   Valiyev "), "Ali Valiyev")
        for bad in ("Ali", "A B", "<b>x</b> y", "Ali 123"):
            with self.assertRaises(ApiError):
                users_svc.validate_full_name(bad)
        self.assertEqual(users_svc.normalize_phone("90 123 45 67"), "+998901234567")
        with self.assertRaises(ApiError):
            users_svc.normalize_phone("12")

    def test_bulk_text_parse(self):
        rows = users_svc.parse_bulk_text("0101 Ali Valiyev +998901234567\n\n0102, Madina Karimova\nxato qator\n0101 Dup Lik")
        good, bad = users_svc.validate_bulk(rows)
        self.assertEqual([g["student_code"] for g in good], ["0101", "0102"])
        self.assertEqual(good[0]["phone"], "+998901234567")
        self.assertEqual(len(bad), 2)                     # noto'g'ri qator + takror ID

    def test_bulk_table_parse(self):
        rows = users_svc.parse_bulk_table([["ID", "Ism", "Tel"], [7, "Ali Valiyev", 901234567], ["0008", "Vali Aliyev", None]])
        good, bad = users_svc.validate_bulk(rows)
        self.assertEqual([g["student_code"] for g in good], ["0007", "0008"])
        self.assertEqual(good[0]["phone"], "+998901234567")
        self.assertEqual(bad, [])


class TestSizeTests(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual((tests_svc.check_size(60), tests_svc.check_size(90)), (60, 90))
        for bad in (0, 30, 75, 100):
            with self.assertRaises(ApiError):
                tests_svc.check_size(bad)

    def test_answer_count_matches_size(self):
        self.assertEqual(len(tests_svc._check_answers(["A"] * 60, 60)), 60)
        with self.assertRaises(ApiError):
            tests_svc._check_answers(["A"] * 90, 60)


if __name__ == "__main__":
    unittest.main()
