from aiogram import Router, types, F
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from app.core.database import AsyncSessionLocal
from app.models.models import User, Ticket, Doctor, Specialty
from app.bot.keyboards import get_main_menu_kb, get_view_single_doctor_kb, get_date_filter_kb
from app.bot.callbacks import TalonListCB
from app.bot.formatters import format_doctor_tickets, format_specialty_tickets
from datetime import timedelta

router = Router()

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
@router.message(F.text == "⚙️ Настройки")
async def cmd_settings(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer("Раздел настроек находится в разработке.", reply_markup=get_main_menu_kb())

@router.message(F.text == "🩺 Создать подписку")
async def menu_subscribe(message: types.Message, state: FSMContext):
    from app.bot.handlers.subscription import cmd_subscribe
    await cmd_subscribe(message, state)

@router.message(F.text == "📋 Мои подписки")
async def menu_subscriptions(message: types.Message, state: FSMContext):
    await state.clear()
    from app.bot.handlers.subscription import list_subscriptions
    await list_subscriptions(message)

@router.message(F.text == "📅 Свободные талоны")
async def menu_tickets(message: types.Message, state: FSMContext):
    await state.clear()
    async with AsyncSessionLocal() as session:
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
            await message.answer("Свободных талонов в данный момент нет. Попробуйте проверить позже.", reply_markup=get_main_menu_kb())
            return
            
        from app.bot.keyboards import get_view_specialties_kb
        await message.answer("Выберите направление для просмотра талонов:", reply_markup=get_view_specialties_kb(specialties))

@router.callback_query(F.data.startswith("viewspec_all_"))
async def process_view_specialty_all(callback: types.CallbackQuery):
    spec_id = int(callback.data.split("_")[2])
    cb = TalonListCB(a="c", o=0, l=20, spec=spec_id)
    await handle_talon_list(callback, cb)

@router.callback_query(F.data.startswith("viewspec_"))
async def process_view_specialty(callback: types.CallbackQuery):
    if callback.data == "viewspec_back":
        async with AsyncSessionLocal() as session:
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
                await callback.message.edit_text("Свободных талонов в данный момент нет.")
                return
                
            from app.bot.keyboards import get_view_specialties_kb
            await callback.message.edit_text("Выберите направление для просмотра талонов:", reply_markup=get_view_specialties_kb(specialties))
        return

    spec_id = int(callback.data.split("_")[1])
    async with AsyncSessionLocal() as session:
        spec_res = await session.execute(select(Specialty).where(Specialty.id == spec_id))
        specialty = spec_res.scalar_one_or_none()
        if not specialty:
            await callback.answer("Направление не найдено.")
            return
            
        result = await session.execute(
            select(Doctor)
            .join(Ticket)
            .where(
                Doctor.specialty_id == spec_id,
                Ticket.status == "available",
                Ticket.date >= func.current_date()
            )
            .distinct()
            .order_by(Doctor.full_name)
        )
        doctors = result.scalars().all()
        if not doctors:
            await callback.message.edit_text(f"Свободных талонов по направлению «{specialty.name}» уже нет.")
            return
            
        from app.bot.keyboards import get_view_doctors_kb
        await callback.message.edit_text(
            f"🩺 <b>Направление:</b> {specialty.name}\n\nВыберите врача для просмотра свободных талонов:",
            reply_markup=get_view_doctors_kb(spec_id, doctors),
            parse_mode="HTML"
        )

@router.callback_query(F.data.startswith("viewdoc_"))
async def process_view_doctor(callback: types.CallbackQuery):
    doc_id = int(callback.data.split("_")[1])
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
    async with AsyncSessionLocal() as session:
        offset = callback_data.o
        limit = callback_data.l
        filter_date = callback_data.decode_date()
        
        stmt = select(Ticket).where(Ticket.status == "available", Ticket.date >= func.current_date())
        
        if callback_data.doc:
            stmt = stmt.where(Ticket.doctor_id == callback_data.doc)
        elif callback_data.spec:
            stmt = stmt.join(Doctor, Ticket.doctor_id == Doctor.id).where(Doctor.specialty_id == callback_data.spec)
            
        if filter_date:
            end_date = filter_date + timedelta(days=7)
            stmt = stmt.where(Ticket.date >= filter_date).where(Ticket.date < end_date)
            
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total_count = await session.scalar(count_stmt)
        
        stmt = stmt.order_by(Ticket.date.asc(), Ticket.time.asc(), Ticket.id.asc()).offset(offset).limit(limit)
        
        if callback_data.doc:
            doc_res = await session.execute(select(Doctor).where(Doctor.id == callback_data.doc).options(selectinload(Doctor.specialty)))
            doctor = doc_res.scalar_one_or_none()
            if not doctor:
                await callback.answer("Врач не найден.")
                return
                
            result = await session.execute(stmt)
            tickets = result.scalars().all()
            
            text = format_doctor_tickets(doctor, tickets, total_count)
            kb = get_view_single_doctor_kb(doctor.specialty_id if doctor.specialty else 0, offset, limit, total_count, doc_id=callback_data.doc, filter_date=filter_date)
            
        elif callback_data.spec:
            spec_res = await session.execute(select(Specialty).where(Specialty.id == callback_data.spec))
            specialty = spec_res.scalar_one_or_none()
            if not specialty:
                await callback.answer("Направление не найдено.")
                return
                
            result = await session.execute(stmt.options(selectinload(Ticket.doctor)))
            tickets = result.scalars().all()
            
            text = format_specialty_tickets(specialty, tickets, total_count)
            kb = get_view_single_doctor_kb(callback_data.spec, offset, limit, total_count, spec_id=callback_data.spec, filter_date=filter_date)
            
        try:
            await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except Exception:
            pass # Ignore "message is not modified" exceptions
        finally:
            await callback.answer()
