# api/telegram.py — ASGI-приложение FastAPI: входящий Telegram webhook
import os, json, asyncio
from typing import Optional, Dict, Any, List
from fastapi import FastAPI, Request
import httpx

from logic import (
    kb_main, kb_goals, kb_done, MAIN_MENU_TEXT,
    add_goal, get_goals, clear_goals, mark_done, get_report,
    set_user_reminder, is_valid_hhmm, set_pending, get_pending, clear_pending
)
from db import get_pool  # чтобы инициализировать схему на холодном старте

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
API_URL = f"https://api.telegram.org/bot{BOT_TOKEN}"

app = FastAPI()

# --- Telegram API helpers ---
async def tg_call(method: str, payload: Dict[str, Any]):
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.post(f"{API_URL}/{method}", json=payload)
        # Можно логировать r.text при отладке
        return r.json()

async def send_message(chat_id: int, text: str, reply_markup: Optional[Dict[str, Any]] = None, parse_mode: Optional[str] = None):
    payload = {"chat_id": chat_id, "text": text}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    if parse_mode:
        payload["parse_mode"] = parse_mode
    return await tg_call("sendMessage", payload)

async def edit_message(chat_id: int, message_id: int, text: str, reply_markup: Optional[Dict[str, Any]] = None, parse_mode: Optional[str] = None):
    payload = {"chat_id": chat_id, "message_id": message_id, "text": text}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    if parse_mode:
        payload["parse_mode"] = parse_mode
    return await tg_call("editMessageText", payload)

async def answer_cb(cb_id: str, text: Optional[str] = None, show_alert: bool = False):
    payload = {"callback_query_id": cb_id}
    if text:
        payload["text"] = text
        payload["show_alert"] = show_alert
    return await tg_call("answerCallbackQuery", payload)

# Гарантируем, что схема БД создана на первом вызове
@app.on_event("startup")
async def _warm():
    await get_pool()

@app.post("/")
@app.post("/telegram")
async def telegram_webhook(request: Request):
    update = await request.json()

    # message
    if "message" in update:
        msg = update["message"]
        chat_id = msg["chat"]["id"]
        text = (msg.get("text") or "").strip()

        # команды
        if text == "/start":
            await send_message(chat_id, MAIN_MENU_TEXT, reply_markup=kb_main())
            return {"ok": True}

        if text.startswith("/setreminder"):
            parts = text.split(maxsplit=1)
            if len(parts) == 2 and is_valid_hhmm(parts[1].strip()):
                hhmm = parts[1].strip()
                await set_user_reminder(chat_id, hhmm)
                await clear_pending(chat_id)
                await send_message(chat_id, f"✅ Персональное напоминание установлено на {hhmm}.", reply_markup=kb_main())
            else:
                await send_message(chat_id, "Формат: /setreminder HH:MM (например, 08:30)")
            return {"ok": True}

        # если ждём текст цели
        pending = await get_pending(chat_id)
        if pending and pending.get("action") == "await_goal_text":
            if not text:
                await send_message(chat_id, "Цель не должна быть пустой. Напиши текст цели.")
            else:
                await add_goal(chat_id, text)
                await clear_pending(chat_id)
                await send_message(chat_id, f"✅ Цель добавлена: {text}", reply_markup=kb_main())
            return {"ok": True}

        # если ждём время
        if pending and pending.get("action") == "await_time":
            if is_valid_hhmm(text):
                await set_user_reminder(chat_id, text)
                await clear_pending(chat_id)
                await send_message(chat_id, f"✅ Персональное напоминание установлено на {text}.", reply_markup=kb_main())
            else:
                await send_message(chat_id, "⛔ Неверный формат. Пример: 09:00 или 20:45. Попробуй ещё раз.")
            return {"ok": True}

        # иначе — просто возвращаем меню-подсказку
        await send_message(chat_id, "Пришли команду или используй кнопки ниже.", reply_markup=kb_main())
        return {"ok": True}

    # callback_query
    if "callback_query" in update:
        cb = update["callback_query"]
        cb_id = cb["id"]
        from_id = cb["from"]["id"]
        msg = cb.get("message") or {}
        chat_id = msg.get("chat", {}).get("id")
        message_id = msg.get("message_id")
        data = cb.get("data") or ""

        if data == "back_main":
            if chat_id and message_id:
                await edit_message(chat_id, message_id, "Главное меню:", reply_markup=kb_main())
            await answer_cb(cb_id)
            return {"ok": True}

        if data == "addgoal":
            await set_pending(from_id, "await_goal_text")
            await send_message(from_id, "✍️ Напиши текст цели одним сообщением.")
            await answer_cb(cb_id)
            return {"ok": True}

        if data == "goals":
            goals = await get_goals(from_id)
            if not goals:
                if chat_id and message_id:
                    await edit_message(chat_id, message_id, "Пока целей нет. Нажми «Добавить цель».", reply_markup=kb_main())
            else:
                if chat_id and message_id:
                    await edit_message(chat_id, message_id, "📋 Твои цели:", reply_markup=kb_goals(goals))
            await answer_cb(cb_id)
            return {"ok": True}

        if data == "done_menu":
            goals = await get_goals(from_id)
            if not goals:
                if chat_id and message_id:
                    await edit_message(chat_id, message_id, "Пока целей нет, нечего отмечать ✅", reply_markup=kb_main())
            else:
                if chat_id and message_id:
                    await edit_message(chat_id, message_id, "Выбери цель, которую выполнил:", reply_markup=kb_done(goals))
            await answer_cb(cb_id)
            return {"ok": True}

        if data.startswith("done:"):
            try:
                gid = int(data.split(":")[1])
                txt = await mark_done(from_id, gid)
                if txt:
                    await send_message(from_id, f"🎉 Отлично! Цель «{txt}» отмечена как выполненная.")
                else:
                    await answer_cb(cb_id, "Цель не найдена.")
            except Exception:
                await answer_cb(cb_id, "Ошибка выбора.")
            else:
                await answer_cb(cb_id)
            return {"ok": True}

        if data == "report":
            rows = await get_report(from_id)
            if not rows:
                if chat_id and message_id:
                    await edit_message(chat_id, message_id, "Отчёт пуст. Пока нет целей/выполнений.", reply_markup=kb_main())
            else:
                text = "📊 Прогресс:\n" + "\n".join(f"• {g}: {c} раз(а)" for g, c in rows)
                if chat_id and message_id:
                    await edit_message(chat_id, message_id, text, reply_markup=kb_main())
            await answer_cb(cb_id)
            return {"ok": True}

        if data == "clear_goals":
            await clear_goals(from_id)
            if chat_id and message_id:
                await edit_message(chat_id, message_id, "🧹 Все цели и прогресс очищены.", reply_markup=kb_main())
            await answer_cb(cb_id)
            return {"ok": True}

        if data == "setreminder":
            await set_pending(from_id, "await_time")
            await send_message(
                from_id,
                "⏰ Сейчас включены фиксированные напоминания **ежедневно в 09:00 и 20:00**.\n"
                "Чтобы добавить *своё* время, просто отправь в чат: **HH:MM** (24ч).\n\n"
                "Либо командой: `/setreminder 08:30`",
                parse_mode="Markdown"
            )
            await answer_cb(cb_id)
            return {"ok": True}

        # noop
        if data == "noop":
            await answer_cb(cb_id)
            return {"ok": True}

        # fallback
        await answer_cb(cb_id)
        return {"ok": True}

    # другие типы апдейтов нам не нужны
    return {"ok": True}
