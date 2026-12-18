import time
import unittest

from backend.initdata import InitDataError, sign_init_data, validate_init_data

TOKEN = "123456:TEST-TOKEN"


class InitDataTests(unittest.TestCase):
    def test_valid(self):
        d = validate_init_data(sign_init_data({"id": 42, "first_name": "A"}, TOKEN), TOKEN)
        self.assertEqual(d["user"]["id"], 42)

    def test_tampered_user_rejected(self):
        s = sign_init_data({"id": 42}, TOKEN).replace("%22id%22%3A42", "%22id%22%3A1")
        with self.assertRaises(InitDataError):
            validate_init_data(s, TOKEN)

    def test_wrong_token_rejected(self):
        with self.assertRaises(InitDataError):
            validate_init_data(sign_init_data({"id": 42}, TOKEN), "999:OTHER")

    def test_expired(self):
        s = sign_init_data({"id": 42}, TOKEN, auth_date=int(time.time()) - 10 * 86400)
        with self.assertRaises(InitDataError):
            validate_init_data(s, TOKEN, max_age=86400)

    def test_missing_hash_and_empty(self):
        for bad in ("", "auth_date=1&user=%7B%7D"):
            with self.assertRaises(InitDataError):
                validate_init_data(bad, TOKEN)

    def test_role_in_payload_is_ignored(self):
        # frontend yuborgan 'role' kabi maydonlar imzoga kirmaydi -> imzo buziladi
        s = sign_init_data({"id": 42}, TOKEN) + "&role=admin"
        with self.assertRaises(InitDataError):
            validate_init_data(s, TOKEN)


if __name__ == "__main__":
    unittest.main()
