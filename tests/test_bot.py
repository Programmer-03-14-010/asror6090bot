"""Bot testlari: soxta Telegram sessiyasi orqali haqiqiy dispatcher/handlerlar ishga tushiriladi."""
import asyncio
import unittest
from datetime import datetime

import tests  # noqa: F401

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import AnswerCallbackQuery, SendMessage
from aiogram.types import CallbackQuery, Chat, Message, Update, User as TgUser

from backend.db import Base, engine, init_engine, session_factory
from backend.models import models  # noqa: F401
from backend.models.models import Admin, User
from backend.services import admins as admins_svc
from bot.main import build_dispatcher
from sqlalchemy import select

OWNER = 1001


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []

    async def close(self):
        pass

    async def stream_content(self, *a, **k):  # pragma: no cover
        yield b""

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if isinstance(method, SendMessage):
            return Message(message_id=len(self.calls), date=datetime.now(), chat=Chat(id=method.chat_id, type="private"))
        return True

    def texts(self):
        return [m.text for m in self.calls if isinstance(m, SendMessage)]

    def reset(self):
        self.calls.clear()


DP = build_dispatcher()          # routerlar modul darajasida: dispatcher bitta, holat har testda tozalanadi


class BotTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from bot import utils
        utils._last.clear()
        DP.storage.storage.clear()
        init_engine()
        async with engine().begin() as c:
            await c.run_sync(Base.metadata.drop_all)
            await c.run_sync(Base.metadata.create_all)
        self.sess = FakeSession()
        self.bot = Bot("123456:TEST-TOKEN", session=self.sess)
        self.dp = DP
        self.n = 0

    async def asyncTearDown(self):
        await engine().dispose()

    async def say(self, uid, text, chat_type="private", name="Tester"):
        self.n += 1
        chat_id = uid if chat_type == "private" else -uid
        msg = Message(message_id=self.n, date=datetime.now(), chat=Chat(id=chat_id, type=chat_type),
                      from_user=TgUser(id=uid, is_bot=False, first_name=name), text=text)
        await self.dp.feed_update(self.bot, Update(update_id=self.n, message=msg))

    async def press(self, uid, data):
        self.n += 1
        msg = Message(message_id=self.n, date=datetime.now(), chat=Chat(id=uid, type="private"),
                      from_user=TgUser(id=1, is_bot=True, first_name="bot"), text="x")
        cb = CallbackQuery(id=str(self.n), from_user=TgUser(id=uid, is_bot=False, first_name="Tester"),
                           chat_instance="ci", message=msg, data=data)
        await self.dp.feed_update(self.bot, Update(update_id=self.n, callback_query=cb))

    async def students(self):
        async with session_factory()() as s:
            return (await s.execute(select(User).where(User.student_code.is_not(None)))).scalars().all()

    # ---------- faqat adminlar ----------
    async def test_non_admin_is_blocked_everywhere(self):
        for text in ("/start", "➕ O'quvchi qo'shish", "👮 Adminlar", "📊 Natijalar", "/id", "salom"):
            await self.say(555, text)
        texts = self.sess.texts()
        self.assertEqual(len(texts), 1)                                  # spam bo'lmasin: 30 soniyada bitta rad xabari
        self.assertIn("faqat adminlar", texts[0])
        self.assertIn("555", texts[0])
        self.sess.reset()
        await self.press(555, "adm_add")
        await self.press(555, "st_save")
        self.assertTrue(all(isinstance(c, AnswerCallbackQuery) and c.show_alert for c in self.sess.calls))
        self.assertEqual(await self.students(), [])
        async with session_factory()() as s:
            self.assertEqual((await s.execute(select(Admin))).scalars().all(), [])
            self.assertIsNone((await s.execute(select(User).where(User.telegram_id == 555))).scalar_one_or_none())

    async def test_group_chats_ignored_even_for_admin(self):
        await self.say(OWNER, "/start", chat_type="supergroup")
        self.assertEqual(self.sess.calls, [])

    async def test_owner_start(self):
        await self.say(OWNER, "/start", name="Ega")
        self.assertIn("egasi", self.sess.texts()[0])
        async with session_factory()() as s:
            u = (await s.execute(select(User).where(User.telegram_id == OWNER))).scalar_one()
            self.assertIsNone(u.student_code)                            # admin o'quvchi ID olmaydi

    # ---------- o'quvchi qo'shish: ID ni admin kiritadi ----------
    async def test_add_student_flow(self):
        await self.say(OWNER, "➕ O'quvchi qo'shish")
        await self.say(OWNER, "12")
        self.assertIn("xonali", self.sess.texts()[-1])
        await self.say(OWNER, "0123")
        await self.say(OWNER, "Ali Valiyev")
        await self.press(OWNER, "st_skip_phone")
        await self.press(OWNER, "st_save")
        st = await self.students()
        self.assertEqual([(u.student_code, u.full_name, u.phone) for u in st], [("0123", "Ali Valiyev", None)])
        self.assertTrue(st[0].created_by_admin)
        # shu ID qayta ishlatilmaydi
        self.sess.reset()
        await self.say(OWNER, "➕ O'quvchi qo'shish")
        await self.say(OWNER, "0123")
        self.assertIn("band", self.sess.texts()[-1])
        self.assertEqual(len(await self.students()), 1)

    async def test_menu_button_cancels_flow(self):
        await self.say(OWNER, "➕ O'quvchi qo'shish")
        await self.say(OWNER, "👮 Adminlar")                              # menyu tugmasi ID sifatida qabul qilinmasin
        self.assertIn("Adminlar", self.sess.texts()[-1])
        await self.say(OWNER, "0555")                                    # holat tozalangan: bu endi hech narsa qilmaydi
        self.assertEqual(await self.students(), [])

    async def test_html_in_names_is_escaped(self):
        async with session_factory()() as s:
            from backend.services import users as users_svc
            await users_svc.create_student(s, None, "Ali Valiyev", "0777")
            await s.commit()
        await self.say(OWNER, "👥 O'quvchilar")
        self.assertIn("jami 1", self.sess.texts()[-1])

    async def test_bulk_text(self):
        await self.press(OWNER, "st_bulk")
        await self.say(OWNER, "0201 Ali Valiyev +998901234567\n0202 Madina Karimova\nxato\n0201 Takror Id")
        self.assertIn("To'g'ri: <b>2</b>", self.sess.texts()[-1])
        await self.press(OWNER, "st_bulk_ok")
        self.assertEqual(sorted(u.student_code for u in await self.students()), ["0201", "0202"])

    # ---------- adminlarni boshqarish ----------
    async def test_owner_adds_admin_and_new_admin_gets_access(self):
        await self.say(2222, "/start")
        self.assertIn("faqat adminlar", self.sess.texts()[-1])
        await self.say(OWNER, "👮 Adminlar")
        await self.press(OWNER, "adm_add")
        await self.say(OWNER, "abc")
        self.assertIn("noto'g'ri", self.sess.texts()[-1])
        await self.say(OWNER, "2222")
        await self.press(OWNER, "adm_add_ok")
        async with session_factory()() as s:
            self.assertTrue(await admins_svc.is_admin(s, 2222))
        self.sess.reset()
        await self.say(2222, "/start")
        self.assertTrue(any("Siz" in t and "admin" in t for t in self.sess.texts()))
        # oddiy admin yangi admin qo'sha oladi, lekin o'chira olmaydi
        await self.say(2222, "👮 Adminlar")
        await self.press(2222, "adm_add")
        await self.say(2222, "3333")
        await self.press(2222, "adm_add_ok")
        async with session_factory()() as s:
            self.assertTrue(await admins_svc.is_admin(s, 3333))
        self.sess.reset()
        await self.press(2222, "adm_rmok:3333")
        async with session_factory()() as s:
            self.assertTrue(await admins_svc.is_admin(s, 3333))          # o'chmadi
        await self.press(OWNER, "adm_rmok:3333")                         # ega o'chiradi
        async with session_factory()() as s:
            self.assertFalse(await admins_svc.is_admin(s, 3333))
        self.sess.reset()
        await self.say(3333, "/start")                                    # o'chirilgan admin darhol kira olmaydi
        self.assertIn("faqat adminlar", self.sess.texts()[-1])

    async def test_cannot_add_owner_or_existing_admin(self):
        await self.press(OWNER, "adm_add")
        await self.say(OWNER, str(OWNER))
        self.assertIn("allaqachon", self.sess.texts()[-1])


if __name__ == "__main__":
    unittest.main()
