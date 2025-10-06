# api/cron.py — эндпоинт для внешнего крон-триггера (cron-job.org)
import os, asyncio
from typing import List, Dict, Any, Optional
from fastapi import FastAPI, Request
import httpx
from zoneinfo import ZoneInfo
from datetime import datetime

from logic import (
    now_hhmm, fixed_times_now, get_users_with_any_goals, get_users_by_reminder_time
)
from db import get_pool  # чтобы схема точно была создана

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
API_URL = f"https://api.telegram.org/bot{BOT_TOKEN}"
TZ = ZoneInfo("Europe/Moscow")

app = FastAPI()

async def tg_send_many(user_ids: List[int], text: str):
    if not user_ids:
        return
    sem = asyncio.Semaphore(10)
    async with httpx.AsyncClient(timeout=10) as client:
        async def send_one(uid: int):
            async with sem:
                try:
                    await client.post(f"{API_URL}/sendMessage", json={"chat_id": uid, "text": text})
                except Exception:
                    pass
        await asyncio.gather(*(send_one(u) for u in user_ids))

@app.on_event("startup")
async def _warm():
    await get_pool()

@app.post("/")
@app.post("/cron")
async def run_cron(request: Request):
    # текущее время в Europe/Moscow
    hhmm = now_hhmm()

    # ФИКС: 09:00 и 20:00 — список целей всем, у кого они есть
    if fixed_times_now():
        users = await get_users_with_any_goals()
        text = "📌 Не забудь свои цели на сегодня!"
        await tg_send_many(users, text)

    # ПЕРСОНАЛЬНЫЕ: пользователи, у кого reminder == текущему HH:MM
    users_custom = await get_users_by_reminder_time(hhmm)
    if users_custom:
        text = "⏰ Твоё персональное напоминание!"
        await tg_send_many(users_custom, text)

    return {"ok": True, "time": hhmm}
