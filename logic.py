# logic.py — вся предметная логика и клавиатуры
from typing import List, Tuple, Optional, Dict, Any
from zoneinfo import ZoneInfo
from datetime import datetime
import re

from db import exec as db_exec, fetch as db_fetch, fetchrow as db_fetchrow

TZ = ZoneInfo("Europe/Moscow")

MAIN_MENU_TEXT = (
    "👋 Привет! Я твой планировщик.\n"
    "Пользуйся кнопками ниже:"
)

def kb_main() -> Dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "➕ Добавить цель", "callback_data": "addgoal"}],
            [{"text": "📋 Список целей", "callback_data": "goals"}],
            [{"text": "✅ Отметить выполненную", "callback_data": "done_menu"}],
            [{"text": "🧹 Очистить цели", "callback_data": "clear_goals"}],
            [{"text": "📊 Отчёт", "callback_data": "report"}],
            [{"text": "⏰ Напоминания (09:00, 20:00) — задать своё", "callback_data": "setreminder"}],
        ]
    }

def kb_goals(goals: List[Tuple[int, str]]) -> Dict[str, Any]:
    rows = [[{"text": f"{i+1}. {text}", "callback_data": "noop"}] for i, (_, text) in enumerate(goals)]
    rows.append([{"text": "◀️ Назад", "callback_data": "back_main"}])
    return {"inline_keyboard": rows}

def kb_done(goals: List[Tuple[int, str]]) -> Dict[str, Any]:
    rows = []
    for i, (gid, text) in enumerate(goals):
        label = f"{i+1}. {text[:40]}{'…' if len(text)>40 else ''}"
        rows.append([{"text": label, "callback_data": f"done:{gid}"}])
    rows.append([{"text": "◀️ Назад", "callback_data": "back_main"}])
    return {"inline_keyboard": rows}

# ---------- DB helpers ----------
async def ensure_user(user_id: int):
    await db_exec("INSERT INTO users(user_id) VALUES ($1) ON CONFLICT DO NOTHING", user_id)

async def add_goal(user_id: int, text: str):
    await ensure_user(user_id)
    await db_exec("INSERT INTO goals(user_id, text) VALUES ($1, $2)", user_id, text)

async def get_goals(user_id: int) -> List[Tuple[int, str]]:
    rows = await db_fetch("SELECT id, text FROM goals WHERE user_id=$1 ORDER BY id", user_id)
    return [(r["id"], r["text"]) for r in rows]

async def clear_goals(user_id: int):
    await db_exec("DELETE FROM goals WHERE user_id=$1", user_id)
    await db_exec("DELETE FROM progress WHERE user_id=$1", user_id)

async def mark_done(user_id: int, goal_id: int) -> Optional[str]:
    row = await db_fetchrow("SELECT text FROM goals WHERE id=$1 AND user_id=$2", goal_id, user_id)
    if not row:
        return None
    await db_exec("""
        INSERT INTO progress(user_id, goal_id, count) VALUES ($1,$2,1)
        ON CONFLICT(user_id, goal_id) DO UPDATE SET count = progress.count + 1
    """, user_id, goal_id)
    return row["text"]

async def get_report(user_id: int) -> List[Tuple[str, int]]:
    rows = await db_fetch("""
        SELECT g.text AS text, COALESCE(p.count,0) AS c
        FROM goals g
        LEFT JOIN progress p ON p.goal_id = g.id AND p.user_id = g.user_id
        WHERE g.user_id=$1
        ORDER BY g.id
    """, user_id)
    return [(r["text"], r["c"]) for r in rows]

async def set_user_reminder(user_id: int, time_str: str):
    await ensure_user(user_id)
    await db_exec("""
        INSERT INTO reminders(user_id, time) VALUES ($1, $2)
        ON CONFLICT(user_id) DO UPDATE SET time=EXCLUDED.time
    """, user_id, time_str)

async def get_users_with_any_goals() -> List[int]:
    rows = await db_fetch("SELECT DISTINCT user_id FROM goals")
    return [r["user_id"] for r in rows]

async def get_users_by_reminder_time(time_str: str) -> List[int]:
    rows = await db_fetch("SELECT user_id FROM reminders WHERE time=$1", time_str)
    return [r["user_id"] for r in rows]

# FSM-замена
async def set_pending(user_id: int, action: str, data: Optional[Dict[str, Any]] = None):
    await db_exec("""
        INSERT INTO pending_actions(user_id, action, data)
        VALUES ($1,$2,$3)
        ON CONFLICT(user_id) DO UPDATE SET action=EXCLUDED.action, data=EXCLUDED.data, created_at=NOW()
    """, user_id, action, data)

async def get_pending(user_id: int) -> Optional[Dict[str, Any]]:
    row = await db_fetchrow("SELECT action, data FROM pending_actions WHERE user_id=$1", user_id)
    return dict(row) if row else None

async def clear_pending(user_id: int):
    await db_exec("DELETE FROM pending_actions WHERE user_id=$1", user_id)

# ---------- helpers ----------
def is_valid_hhmm(s: str) -> bool:
    return bool(re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", s or ""))

def now_hhmm() -> str:
    return datetime.now(TZ).strftime("%H:%M")

def fixed_times_now() -> Optional[str]:
    cur = now_hhmm()
    return cur if cur in ("09:00", "20:00") else None
