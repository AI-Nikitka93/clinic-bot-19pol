import time
from typing import Any, Dict, Optional, Tuple
from aiogram.types import InlineKeyboardMarkup
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.models import Specialty, Doctor, Ticket
from app.bot.keyboards import get_view_specialties_kb, get_view_doctors_kb

class MenuCache:
    """
    High-performance in-memory TTL cache for bot menus and keyboards.
    Caches built keyboard markups and database results to ensure
    menu generation completes in < 100ms (typically sub-millisecond).
    """
    def __init__(self, default_ttl: float = 60.0):
        self.default_ttl = default_ttl
        self._cache: Dict[str, Tuple[float, Any]] = {}

    def get(self, key: str) -> Optional[Any]:
        if key in self._cache:
            expires_at, val = self._cache[key]
            if time.monotonic() < expires_at:
                return val
            del self._cache[key]
        return None

    def set(self, key: str, value: Any, ttl: Optional[float] = None) -> None:
        t = ttl if ttl is not None else self.default_ttl
        self._cache[key] = (time.monotonic() + t, value)

    def invalidate(self, prefix: Optional[str] = None) -> None:
        if prefix is None:
            self._cache.clear()
        else:
            keys_to_del = [k for k in self._cache if k.startswith(prefix)]
            for k in keys_to_del:
                del self._cache[k]

    def __len__(self) -> int:
        now = time.monotonic()
        return sum(1 for exp, _ in self._cache.values() if now < exp)

menu_cache = MenuCache(default_ttl=60.0)

async def get_cached_view_specialties_kb(session: AsyncSession, ttl: float = 60.0) -> Optional[InlineKeyboardMarkup]:
    """
    Generate or retrieve from in-memory cache the specialties selection keyboard.
    Uses indexed queries on Ticket (status, date) and Doctor (specialty_id).
    """
    cache_key = "menu:view_specialties"
    cached = menu_cache.get(cache_key)
    if cached is not None:
        return cached

    result = await session.execute(
        select(Specialty)
        .join(Doctor)
        .join(Ticket)
        .where(Ticket.status == "available", Ticket.date >= func.current_date())
        .distinct()
        .order_by(Specialty.name)
    )
    specialties = result.scalars().all()
    if not specialties:
        return None

    kb = get_view_specialties_kb(specialties)
    menu_cache.set(cache_key, kb, ttl=ttl)
    return kb

async def get_cached_view_doctors_kb(session: AsyncSession, specialty_id: int, ttl: float = 60.0) -> Optional[InlineKeyboardMarkup]:
    """
    Generate or retrieve from in-memory cache the doctors selection keyboard for a specialty.
    Uses index queries on Doctor (specialty_id) and Ticket (doctor_id, status, date).
    """
    cache_key = f"menu:view_doctors:{specialty_id}"
    cached = menu_cache.get(cache_key)
    if cached is not None:
        return cached

    result = await session.execute(
        select(Doctor)
        .join(Ticket)
        .where(
            Doctor.specialty_id == specialty_id,
            Ticket.status == "available",
            Ticket.date >= func.current_date()
        )
        .distinct()
        .order_by(Doctor.full_name)
    )
    doctors = result.scalars().all()
    if not doctors:
        return None

    kb = get_view_doctors_kb(specialty_id, doctors)
    menu_cache.set(cache_key, kb, ttl=ttl)
    return kb
