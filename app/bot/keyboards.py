from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
from datetime import date, timedelta
from app.bot.callbacks import TalonListCB

def get_sources_kb(sources) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for s in sources:
        builder.button(text=s.name, callback_data=f"source_{s.id}")
    builder.adjust(1)
    return builder.as_markup()

def get_specialties_kb(specialties) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for sp in specialties:
        builder.button(text=sp.name, callback_data=f"specialty_{sp.id}")
    builder.button(text="Все специальности", callback_data="specialty_all")
    builder.adjust(1)
    return builder.as_markup()

def get_doctors_kb(doctors) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for d in doctors:
        builder.button(text=d.full_name, callback_data=f"doctor_{d.id}")
    builder.button(text="Все врачи", callback_data="doctor_all")
    builder.adjust(1)
    return builder.as_markup()

def get_filters_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="Любое время (пропустить)", callback_data="filter_skip")
    return builder.as_markup()

def get_subscriptions_kb(subscriptions) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for sub in subscriptions:
        if sub.doctor:
            desc = f"👨‍⚕️ {sub.doctor.full_name}"
        elif sub.specialty:
            desc = f"🩺 {sub.specialty.name}"
        else:
            desc = "Все врачи"
        builder.button(text=f"❌ {desc}", callback_data=f"delsub_{sub.id}")
    builder.adjust(1)
    return builder.as_markup()

def get_main_menu_kb() -> ReplyKeyboardMarkup:
    kb = [
        [
            KeyboardButton(text="📅 Свободные талоны онлайн"),
            KeyboardButton(text="🩺 Создать подписку")
        ],
        [
            KeyboardButton(text="📋 Мои подписки"),
            KeyboardButton(text="ℹ️ Как попасть к врачу / Справка")
        ],
        [
            KeyboardButton(text="⚙️ Настройки")
        ]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

main_menu_keyboard = get_main_menu_kb

def get_settings_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🔄 Перезапустить бота", callback_data="restart_bot")
    builder.adjust(1)
    return builder.as_markup()

def format_specialty_button_label(spec_name: str, ticket_count: int = 0) -> str:
    if ticket_count > 0:
        return f"🟢 {spec_name} ({ticket_count})"

    lower_name = spec_name.lower()
    if any(k in lower_name for k in ["хирург", "травматолог"]):
        return f"🔴 {spec_name} (живая очередь)"
    elif any(k in lower_name for k in ["невролог", "эндокринолог", "уролог"]):
        return f"🔴 {spec_name} (по направлению)"
    else:
        return f"🔴 {spec_name} (запись по тел. 352-65-81)"

def get_view_specialties_kb(specialties) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for sp in specialties:
        count = getattr(sp, "ticket_count", 0)
        btn_label = format_specialty_button_label(sp.name, count)
        builder.button(text=btn_label, callback_data=f"viewspec_{sp.id}")
    builder.adjust(1)
    return builder.as_markup()

def get_view_doctors_kb(specialty_id, doctors) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for d in doctors:
        builder.button(text=f"👨‍⚕️ {d.full_name}", callback_data=f"viewdoc_{d.id}")
    builder.button(text="👥 Все врачи направления", callback_data=f"viewspec_all_{specialty_id}")
    builder.button(text="🔙 К выбору направлений", callback_data="viewspec_back")
    builder.adjust(1)
    return builder.as_markup()

def append_pagination(builder: InlineKeyboardBuilder, current_offset: int, limit: int, total_count: int, doc_id: int = None, spec_id: int = None, filter_date: date = None):
    nav_buttons = []
    encoded_date = TalonListCB.encode_date(filter_date) if filter_date else None
    
    if current_offset > 0:
        prev_offset = max(0, current_offset - limit)
        nav_buttons.append(InlineKeyboardButton(
            text="⬅️ Назад", 
            callback_data=TalonListCB(a="p", o=prev_offset, l=limit, d=encoded_date, doc=doc_id, spec=spec_id).pack()
        ))
        
    current_page = (current_offset // limit) + 1
    total_pages = ((total_count - 1) // limit) + 1 if total_count > 0 else 1
    
    nav_buttons.append(InlineKeyboardButton(text=f"{current_page} / {total_pages}", callback_data="ignore"))
    
    if current_offset + limit < total_count:
        next_offset = current_offset + limit
        nav_buttons.append(InlineKeyboardButton(
            text="Вперед ➡️", 
            callback_data=TalonListCB(a="n", o=next_offset, l=limit, d=encoded_date, doc=doc_id, spec=spec_id).pack()
        ))
        
    if nav_buttons:
        builder.row(*nav_buttons)

def get_view_single_doctor_kb(specialty_id: int, current_offset: int, limit: int, total_count: int, doc_id: int = None, spec_id: int = None, filter_date: date = None) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    
    encoded_date = TalonListCB.encode_date(filter_date) if filter_date else None
    builder.button(
        text="📅 Фильтр по датам", 
        callback_data=f"filter_menu_{doc_id or 0}_{spec_id or 0}"
    )
    
    append_pagination(builder, current_offset, limit, total_count, doc_id, spec_id, filter_date)
    
    if total_count == 0 and doc_id:
        builder.row(InlineKeyboardButton(text="🔔 Уведомить, когда появятся талоны", callback_data=f"watch_doc_{doc_id}"))

    builder.row(InlineKeyboardButton(text="🔙 К выбору врачей", callback_data=f"viewspec_{specialty_id}"))
    builder.row(InlineKeyboardButton(text="🔙 К выбору направлений", callback_data="viewspec_back"))
    
    return builder.as_markup()

def get_date_filter_kb(doc_id: int = None, spec_id: int = None) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    today = date.today()
    next_week = today + timedelta(days=(7 - today.weekday()))
    
    enc_today = TalonListCB.encode_date(today)
    enc_next_week = TalonListCB.encode_date(next_week)
    
    builder.button(
        text="Эта неделя", 
        callback_data=TalonListCB(a="f", o=0, l=20, d=enc_today, doc=doc_id, spec=spec_id).pack()
    )
    builder.button(
        text="Следующая неделя", 
        callback_data=TalonListCB(a="f", o=0, l=20, d=enc_next_week, doc=doc_id, spec=spec_id).pack()
    )
    builder.row(InlineKeyboardButton(
        text="❌ Сбросить фильтр", 
        callback_data=TalonListCB(a="c", o=0, l=20, doc=doc_id, spec=spec_id).pack()
    ))
    
    # Back button to regular view
    builder.row(InlineKeyboardButton(
        text="🔙 Вернуться к талонам",
        callback_data=TalonListCB(a="c", o=0, l=20, doc=doc_id, spec=spec_id).pack()
    ))
    
    return builder.as_markup()
