import logging
import time
from datetime import datetime, timezone, timedelta
from aiogram import Router, types, F
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from app.core.database import AsyncSessionLocal
from app.models.models import User, Ticket, Doctor, Specialty, Subscription
from app.bot.keyboards import (
    get_main_menu_kb,
    get_view_single_doctor_kb,
    get_date_filter_kb,
    get_view_specialties_kb,
    get_view_doctors_kb,
)
from app.bot.callbacks import TalonListCB
from app.bot.formatters import format_doctor_tickets, format_specialty_tickets

logger = logging.getLogger(__name__)

router = Router()

# In-Memory Cache for specialties with available tickets (TTL: 300 seconds)
_specialties_cache = {"data": None, "expires_at": 0.0}
SPECIALTIES_CACHE_TTL = 300.0


def invalidate_specialties_cache():
    """Clear the specialties in-memory cache when fresh tickets are saved."""
    _specialties_cache["data"] = None
    _specialties_cache["expires_at"] = 0.0


async def _get_specialties_with_tickets():
    """
    Serve specialties from in-memory cache immediately (<1ms) if valid and non-empty.
    If cache miss, execute optimized query, update cache, and return.
    Includes all specialties of the clinic with active ticket counts attached.
    """
    now = time.time()
    if _specialties_cache["data"] and now < _specialties_cache["expires_at"]:
        return _specialties_cache["data"]

    async with AsyncSessionLocal() as session:
        # 1. Fetch all specialties
        result = await session.execute(
            select(Specialty).order_by(Specialty.name)
        )
        all_specialties = list(result.scalars().all())

        # 2. Fetch available ticket counts per specialty
        counts_res = await session.execute(
            select(Doctor.specialty_id, func.count(Ticket.id))
            .join(Ticket, Ticket.doctor_id == Doctor.id)
            .where(
                Ticket.status == "available",
                Ticket.date >= func.current_date()
            )
            .group_by(Doctor.specialty_id)
        )
        counts_map = dict(counts_res.all())

        for sp in all_specialties:
            sp.ticket_count = counts_map.get(sp.id, 0)

        # Sort: specialties with available tickets first (descending count), then alphabetically
        all_specialties.sort(
            key=lambda s: (0 if getattr(s, "ticket_count", 0) > 0 else 1, -getattr(s, "ticket_count", 0), s.name)
        )

        if all_specialties:
            _specialties_cache["data"] = all_specialties
            _specialties_cache["expires_at"] = now + SPECIALTIES_CACHE_TTL
        else:
            _specialties_cache["data"] = None
            _specialties_cache["expires_at"] = 0.0
        return all_specialties


_doctor_live_scrape_cooldown: dict[int, float] = {}


async def _maybe_refresh_doctor_live(doc_id: int):
    """
    Live on-demand refresh: If user opens a doctor and no tickets exist or last update was > 15 minutes ago,
    invoke scrape_doctor_live(doc_id) from app.scraper.tasks to fetch fresh tickets directly from clinic.
    """
    if time.time() - _doctor_live_scrape_cooldown.get(doc_id, 0.0) < 30.0:
        return

    now_utc = datetime.now(timezone.utc)
    needs_refresh = False

    async with AsyncSessionLocal() as session:
        stat_res = await session.execute(
            select(
                func.count(Ticket.id),
                func.max(Ticket.last_seen_at)
            ).where(
                Ticket.doctor_id == doc_id,
                Ticket.status == "available",
                Ticket.date >= func.current_date()
            )
        )
        t_count, max_last_seen = stat_res.one()

    if t_count == 0 or max_last_seen is None:
        needs_refresh = True
    else:
        if max_last_seen.tzinfo is None:
            max_last_seen = max_last_seen.replace(tzinfo=timezone.utc)
        if (now_utc - max_last_seen) > timedelta(minutes=15):
            needs_refresh = True

    if needs_refresh:
        _doctor_live_scrape_cooldown[doc_id] = time.time()
        try:
            from app.scraper.tasks import scrape_doctor_live
            await scrape_doctor_live(doc_id)
        except Exception as e:
            logger.warning(f"Live on-demand scrape failed for doctor {doc_id}: {e}")
    else:
        _doctor_live_scrape_cooldown[doc_id] = time.time()


@router.message(CommandStart())
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.telegram_id == message.from_user.id))
        user = result.scalar_one_or_none()
        if not user:
            user = User(
                telegram_id=message.from_user.id,
                username=message.from_user.username
            )
            session.add(user)
            await session.commit()
    await message.answer(
        "👋 Добро пожаловать в бот мониторинга талонов 19-й поликлиники!\n\n"
        "С помощью этого бота вы можете подписаться на появление свободных талонов к нужным врачам, "
        "а также просматривать актуальное расписание.",
        reply_markup=get_main_menu_kb()
    )


@router.message(Command("help"))
async def cmd_help(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "Используйте кнопки меню внизу для управления ботом:\n"
        "🩺 Создать подписку — подписаться на появление талонов\n"
        "📋 Мои подписки — посмотреть/удалить ваши подписки\n"
        "📅 Свободные талоны — показать список доступных талонов прямо сейчас\n"
        "⚙️ Настройки — настройки уведомлений",
        reply_markup=get_main_menu_kb()
    )


@router.message(Command("settings"))
@router.message(F.text.in_({"⚙️ Настройки", "Настройки"}))
async def cmd_settings(message: types.Message, state: FSMContext):
    await state.clear()
    from app.bot.keyboards import get_settings_kb
    await message.answer(
        "⚙️ <b>Настройки бота</b>\n\n"
        "Если у вас возникли неполадки с меню, отображением врачей или расписанием, "
        "вы можете перезапустить бота и сбросить текущую сессию:",
        reply_markup=get_settings_kb(),
        parse_mode="HTML"
    )


@router.callback_query(F.data == "restart_bot")
async def process_restart_bot(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    invalidate_specialties_cache()
    from app.bot.cache import menu_cache
    menu_cache.invalidate()
    try:
        await callback.message.delete()
    except Exception as e:
        logger.debug(f"Could not delete settings message on restart: {e}")
    await callback.message.answer(
        "🔄 <b>Бот успешно перезапущен!</b>\n\n"
        "Сессия диалога и кэш меню обновлены до актуального состояния.\n"
        "Выберите нужное действие в меню ниже:",
        reply_markup=get_main_menu_kb(),
        parse_mode="HTML"
    )
    await callback.answer("Бот перезапущен!")


@router.message(Command("restart"))
@router.message(F.text.in_({"🔄 Перезапустить бота", "Перезапустить бота", "Перезапустить", "Перезагрузить"}))
async def cmd_restart(message: types.Message, state: FSMContext):
    await state.clear()
    invalidate_specialties_cache()
    from app.bot.cache import menu_cache
    menu_cache.invalidate()
    await message.answer(
        "🔄 <b>Бот успешно перезапущен!</b>\n\n"
        "Сессия диалога и кэш меню обновлены до актуального состояния.\n"
        "Выберите нужное действие в меню ниже:",
        reply_markup=get_main_menu_kb(),
        parse_mode="HTML"
    )


@router.message(F.text == "🩺 Создать подписку")
async def menu_subscribe(message: types.Message, state: FSMContext):
    from app.bot.handlers.subscription import cmd_subscribe
    await cmd_subscribe(message, state)


@router.message(F.text == "📋 Мои подписки")
async def menu_subscriptions(message: types.Message, state: FSMContext):
    await state.clear()
    from app.bot.handlers.subscription import list_subscriptions
    await list_subscriptions(message)


@router.message(F.text.in_({"📅 Свободные талоны", "📅 Свободные талоны онлайн"}))
async def menu_tickets(message: types.Message, state: FSMContext):
    await state.clear()
    specialties = await _get_specialties_with_tickets()
    if not specialties:
        await message.answer("Свободных талонов в данный момент нет. Попробуйте проверить позже.", reply_markup=get_main_menu_kb())
        return

    await message.answer("Выберите направление для просмотра талонов:", reply_markup=get_view_specialties_kb(specialties))


@router.callback_query(F.data.startswith("viewspec_all_"))
async def process_view_specialty_all(callback: types.CallbackQuery):
    spec_id = int(callback.data.split("_")[2])
    cb = TalonListCB(a="c", o=0, l=20, spec=spec_id)
    await handle_talon_list(callback, cb)


@router.callback_query(F.data.startswith("viewspec_"))
async def process_view_specialty(callback: types.CallbackQuery):
    if callback.data == "viewspec_back":
        specialties = await _get_specialties_with_tickets()
        if not specialties:
            await callback.message.edit_text("Свободных талонов в данный момент нет.")
            return

        await callback.message.edit_text("Выберите направление для просмотра талонов:", reply_markup=get_view_specialties_kb(specialties))
        return

    spec_id = int(callback.data.split("_")[1])
    async with AsyncSessionLocal() as session:
        spec_res = await session.execute(select(Specialty).where(Specialty.id == spec_id))
        specialty = spec_res.scalar_one_or_none()
        if not specialty:
            await callback.answer("Направление не найдено.")
            return

        # Check count of available tickets for this specialty
        tickets_count_res = await session.execute(
            select(func.count(Ticket.id))
            .join(Doctor, Ticket.doctor_id == Doctor.id)
            .where(
                Doctor.specialty_id == spec_id,
                Ticket.status == "available",
                Ticket.date >= func.current_date()
            )
        )
        t_count = tickets_count_res.scalar() or 0
        if t_count == 0:
            # Paused online booking: show emergency notice with resume watcher button
            from aiogram.utils.keyboard import InlineKeyboardBuilder
            builder = InlineKeyboardBuilder()
            builder.button(text="🔔 Уведомить, когда появятся талоны онлайн", callback_data=f"watch_spec_{spec_id}")
            builder.button(text="🔙 К выбору направлений", callback_data="viewspec_back")
            builder.adjust(1)

            msg_text = (
                f"⚠️ <b>{specialty.name}</b>\n\n"
                "Поликлиника временно приостановила интернет-запись к специалистам этого профиля.\n\n"
                "📞 <b>Прием ведется по живой очереди либо запись доступна по телефонам стола справок:</b>\n"
                "• 8 (017) 352-65-81\n"
                "• 8 (017) 355-65-82\n"
                "• 8 (025) 501-30-85\n\n"
                "Вы можете нажать кнопку ниже, чтобы бот уведомил вас в ту же секунду, когда интернет-запись снова откроется!"
            )
            await callback.message.edit_text(msg_text, reply_markup=builder.as_markup(), parse_mode="HTML")
            return

        result = await session.execute(
            select(Doctor)
            .where(Doctor.specialty_id == spec_id)
            .order_by(Doctor.full_name)
        )
        doctors = result.scalars().all()
        if not doctors:
            await callback.message.edit_text(f"Врачей по направлению «{specialty.name}» не найдено.")
            return

        await callback.message.edit_text(
            f"🩺 <b>Направление:</b> {specialty.name}\n\nВыберите врача для просмотра свободных талонов:",
            reply_markup=get_view_doctors_kb(spec_id, doctors),
            parse_mode="HTML"
        )


@router.callback_query(F.data.startswith("watch_spec_"))
async def process_watch_specialty(callback: types.CallbackQuery):
    spec_id = int(callback.data.split("_")[2])
    async with AsyncSessionLocal() as session:
        user_res = await session.execute(select(User).where(User.telegram_id == callback.from_user.id))
        user = user_res.scalar_one_or_none()
        if not user:
            user = User(telegram_id=callback.from_user.id, username=callback.from_user.username)
            session.add(user)
            await session.commit()
            await session.refresh(user)

        spec = await session.get(Specialty, spec_id)
        if not spec:
            await callback.answer("Специальность не найдена.")
            return

        sub_res = await session.execute(
            select(Subscription).where(
                Subscription.user_id == user.id,
                Subscription.specialty_id == spec_id,
                Subscription.doctor_id.is_(None)
            )
        )
        existing_sub = sub_res.scalar_one_or_none()
        if not existing_sub:
            new_sub = Subscription(
                user_id=user.id,
                source_id=spec.source_id,
                specialty_id=spec_id,
                doctor_id=None
            )
            session.add(new_sub)
            await session.commit()

    from aiogram.utils.keyboard import InlineKeyboardBuilder
    builder = InlineKeyboardBuilder()
    builder.button(text="🔙 К выбору направлений", callback_data="viewspec_back")
    builder.adjust(1)

    await callback.message.edit_text(
        f"✅ <b>Сторож возобновления активирован!</b>\n\n"
        f"Вы успешно подписались на возобновление интернет-записи по направлению «{spec.name}».\n\n"
        f"Как только поликлиника откроет талоны онлайн, бот мгновенно пришлет вам уведомление со ссылкой на запись!",
        reply_markup=builder.as_markup(),
        parse_mode="HTML"
    )
    await callback.answer("Подписка сохранена!")


@router.callback_query(F.data.startswith("watch_doc_"))
async def process_watch_doctor(callback: types.CallbackQuery):
    doc_id = int(callback.data.split("_")[2])
    async with AsyncSessionLocal() as session:
        user_res = await session.execute(select(User).where(User.telegram_id == callback.from_user.id))
        user = user_res.scalar_one_or_none()
        if not user:
            user = User(telegram_id=callback.from_user.id, username=callback.from_user.username)
            session.add(user)
            await session.commit()
            await session.refresh(user)

        doc_res = await session.execute(
            select(Doctor).where(Doctor.id == doc_id).options(selectinload(Doctor.specialty))
        )
        doctor = doc_res.scalar_one_or_none()
        if not doctor:
            await callback.answer("Врач не найден.")
            return

        sub_res = await session.execute(
            select(Subscription).where(
                Subscription.user_id == user.id,
                Subscription.doctor_id == doc_id
            )
        )
        existing_sub = sub_res.scalar_one_or_none()
        if not existing_sub:
            new_sub = Subscription(
                user_id=user.id,
                source_id=doctor.specialty.source_id if doctor.specialty else 1,
                specialty_id=doctor.specialty_id,
                doctor_id=doctor.id
            )
            session.add(new_sub)
            await session.commit()

    from aiogram.utils.keyboard import InlineKeyboardBuilder
    builder = InlineKeyboardBuilder()
    builder.button(text="🔙 К выбору врачей", callback_data=f"viewspec_{doctor.specialty_id}")
    builder.button(text="🔙 К выбору направлений", callback_data="viewspec_back")
    builder.adjust(1)

    await callback.message.edit_text(
        f"✅ <b>Сторож возобновления активирован!</b>\n\n"
        f"Вы успешно подписались на врача <b>{doctor.full_name}</b>.\n\n"
        f"Как только появятся свободные талоны, бот мгновенно уведомит вас!",
        reply_markup=builder.as_markup(),
        parse_mode="HTML"
    )
    await callback.answer("Подписка сохранена!")


@router.callback_query(F.data.startswith("viewdoc_"))
async def process_view_doctor(callback: types.CallbackQuery):
    doc_id = int(callback.data.split("_")[1])
    await _maybe_refresh_doctor_live(doc_id)
    cb = TalonListCB(a="c", o=0, l=20, doc=doc_id)
    await handle_talon_list(callback, cb)


@router.callback_query(F.data.startswith("filter_menu_"))
async def process_filter_menu(callback: types.CallbackQuery):
    parts = callback.data.split("_")
    doc_id = int(parts[2]) if int(parts[2]) != 0 else None
    spec_id = int(parts[3]) if int(parts[3]) != 0 else None

    await callback.message.edit_text(
        "📅 <b>Выберите период для показа талонов:</b>",
        reply_markup=get_date_filter_kb(doc_id, spec_id),
        parse_mode="HTML"
    )


@router.callback_query(TalonListCB.filter(F.a.in_({"c", "n", "p", "f"})))
async def handle_talon_list(callback: types.CallbackQuery, callback_data: TalonListCB):
    if callback_data.doc and callback_data.a == "c":
        await _maybe_refresh_doctor_live(callback_data.doc)

    async with AsyncSessionLocal() as session:
        offset = callback_data.o
        limit = callback_data.l
        filter_date = callback_data.decode_date()

        if callback_data.doc:
            doc_id = callback_data.doc
            doc_res = await session.execute(
                select(Doctor)
                .where(Doctor.id == doc_id)
                .options(selectinload(Doctor.specialty))
            )
            doctor = doc_res.scalar_one_or_none()
            if not doctor:
                await callback.answer("Врач не найден.")
                return

            base_conditions = [
                Ticket.doctor_id == doc_id,
                Ticket.status == "available",
                Ticket.date >= func.current_date()
            ]
            if filter_date:
                end_date = filter_date + timedelta(days=7)
                base_conditions.extend([
                    Ticket.date >= filter_date,
                    Ticket.date < end_date
                ])

            stmt = (
                select(Ticket, func.count(Ticket.id).over().label("total_count"))
                .where(*base_conditions)
                .order_by(Ticket.date.asc(), Ticket.time.asc(), Ticket.id.asc())
                .offset(offset)
                .limit(limit)
            )
            ticket_rows = (await session.execute(stmt)).all()
            if ticket_rows:
                total_count = ticket_rows[0][1]
                tickets = [r[0] for r in ticket_rows]
            else:
                if offset > 0:
                    total_count = await session.scalar(select(func.count(Ticket.id)).where(*base_conditions)) or 0
                else:
                    total_count = 0
                tickets = []

            text = format_doctor_tickets(doctor, tickets, total_count)
            kb = get_view_single_doctor_kb(
                doctor.specialty_id if doctor.specialty else 0,
                offset,
                limit,
                total_count,
                doc_id=doc_id,
                filter_date=filter_date
            )

        elif callback_data.spec:
            spec_res = await session.execute(select(Specialty).where(Specialty.id == callback_data.spec))
            specialty = spec_res.scalar_one_or_none()
            if not specialty:
                await callback.answer("Направление не найдено.")
                return

            base_conditions = [
                Ticket.status == "available",
                Ticket.date >= func.current_date()
            ]
            if filter_date:
                end_date = filter_date + timedelta(days=7)
                base_conditions.extend([
                    Ticket.date >= filter_date,
                    Ticket.date < end_date
                ])

            stmt = (
                select(Ticket, func.count(Ticket.id).over().label("total_count"))
                .join(Doctor, Ticket.doctor_id == Doctor.id)
                .options(selectinload(Ticket.doctor))
                .where(Doctor.specialty_id == callback_data.spec, *base_conditions)
                .order_by(Ticket.date.asc(), Ticket.time.asc(), Ticket.id.asc())
                .offset(offset)
                .limit(limit)
            )
            spec_rows = (await session.execute(stmt)).all()
            if spec_rows:
                total_count = spec_rows[0][1]
                tickets = [r[0] for r in spec_rows]
            else:
                if offset > 0:
                    sub_stmt = select(Ticket).join(Doctor, Ticket.doctor_id == Doctor.id).where(Doctor.specialty_id == callback_data.spec, *base_conditions)
                    total_count = await session.scalar(select(func.count()).select_from(sub_stmt.subquery())) or 0
                else:
                    total_count = 0
                tickets = []

            text = format_specialty_tickets(specialty, tickets, total_count)
            kb = get_view_single_doctor_kb(
                callback_data.spec,
                offset,
                limit,
                total_count,
                spec_id=callback_data.spec,
                filter_date=filter_date
            )

        try:
            await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except Exception:
            pass  # Ignore "message is not modified" exceptions
        finally:
            await callback.answer()
