# db.py — подключение к Postgres (Neon) и схема
import os, ssl, asyncio
import asyncpg

DATABASE_URL = os.environ["DATABASE_URL"]  # пример: postgres://user:pass@host/db
_pool = None

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
  user_id BIGINT PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS goals (
  id SERIAL PRIMARY KEY,
  user_id BIGINT NOT NULL,
  text TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS progress (
  user_id BIGINT NOT NULL,
  goal_id INTEGER NOT NULL,
  count INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, goal_id)
);

CREATE TABLE IF NOT EXISTS reminders (
  user_id BIGINT PRIMARY KEY,
  time TEXT NOT NULL  -- 'HH:MM' (00-23:00-59)
);

-- простая имитация FSM: какой шаг ждём от пользователя
CREATE TABLE IF NOT EXISTS pending_actions (
  user_id BIGINT PRIMARY KEY,
  action TEXT NOT NULL,        -- 'await_goal_text' | 'await_time'
  data JSONB,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""

async def get_pool():
    global _pool
    if _pool is None:
        # Neon требует TLS — включаем ssl=True
        _pool = await asyncpg.create_pool(
            DATABASE_URL, min_size=1, max_size=5, timeout=10, ssl=True
        )
        # создаём схему
        async with _pool.acquire() as conn:
            await conn.execute(SCHEMA_SQL)
    return _pool

# вспомогательная обёртка для единичных запросов
async def exec(query: str, *args):
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.execute(query, *args)

async def fetch(query: str, *args):
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetch(query, *args)

async def fetchrow(query: str, *args):
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow(query, *args)
