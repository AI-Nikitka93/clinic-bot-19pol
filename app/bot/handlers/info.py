import logging
from aiogram import Router, types, F
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder

logger = logging.getLogger(__name__)

router = Router()

INFO_TEXT = (
    "🏥 <b>Информация УЗ «19-я центральная районная поликлиника»</b>\n\n"
    "⚠️ <i>По техническим причинам заказ талонов через Интернет поликлиникой временно приостановлен для большинства врачей.</i>\n\n"
    "📞 <b>Телефоны стола справок (07:00–20:00):</b>\n"
    "• 8 (017) 352-65-81\n"
    "• 8 (017) 355-65-82\n"
    "• 8 (025) 501-30-85 (А1/Life)\n"
    "• 8 (017) 300-48-33 (Амбулатория «Магистр»)\n\n"
    "🚶 <b>БЕЗ ТАЛОНОВ (Живая очередь):</b>\n"
    "• <b>Травматолог / Хирург:</b> каб. травматологии с 08:00 до 20:00 (прием пациентов 19 ЦРП). Ночью (20:00–08:00) — дежурные поликлиники.\n"
    "• <b>Доврачебный прием:</b> каб. 108, 110.\n"
    "• <b>Смотровые кабинеты:</b> женский — каб. 209, мужской — каб. 310.\n\n"
    "📋 <b>ТОЛЬКО ПО НАПРАВЛЕНИЮ терапевта:</b>\n"
    "• Невролог, Эндокринолог, Уролог.\n"
    "• <b>Кардиолог:</b> в 8-й городской поликлинике.\n"
    "• <b>Онколог:</b> в Минском городском онкоцентре (МГКОЦ).\n"
    "• <b>Гастроэнтеролог / Ревматолог:</b> в Диагностическом центре (МКДЦ)."
)


def get_info_inline_kb() -> types.InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="📋 Свободные онлайн", callback_data="viewspec_back")
    builder.button(text="🩺 Подписаться на врача", callback_data="info_subscribe")
    builder.button(text="🔄 Обновить", callback_data="info_refresh")
    builder.adjust(2, 1)
    return builder.as_markup()


@router.message(Command("info"))
@router.message(F.text == "ℹ️ Как попасть к врачу / Справка")
async def cmd_info(message: types.Message):
    await message.answer(
        INFO_TEXT,
        reply_markup=get_info_inline_kb(),
        parse_mode="HTML"
    )


@router.callback_query(F.data == "info_refresh")
async def process_info_refresh(callback: types.CallbackQuery):
    try:
        await callback.message.edit_text(
            INFO_TEXT,
            reply_markup=get_info_inline_kb(),
            parse_mode="HTML"
        )
    except Exception:
        pass
    await callback.answer("Информация актуальна")


@router.callback_query(F.data == "info_subscribe")
async def process_info_subscribe(callback: types.CallbackQuery):
    from app.bot.keyboards import get_main_menu_kb
    await callback.answer()
    await callback.message.answer(
        "🩺 Используйте кнопку <b>«🩺 Создать подписку»</b> в меню внизу или команду /subscribe, "
        "чтобы выбрать врача и получать уведомления о талонах.",
        reply_markup=get_main_menu_kb(),
        parse_mode="HTML"
    )
