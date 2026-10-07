import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, patch, MagicMock
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool
from sqlalchemy import select

from app.models.models import Base, Source, Specialty, Doctor, Ticket, User, Subscription
from app.bot.handlers.info import cmd_info, process_info_refresh, INFO_TEXT
from app.bot.keyboards import get_main_menu_kb, format_specialty_button_label, get_view_specialties_kb
from app.bot.handlers.base import process_view_specialty, process_watch_specialty, process_watch_doctor


@pytest_asyncio.fixture
async def info_test_db():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with session_factory() as session:
        src = Source(id=1, name="19-я поликлиника", base_url="http://self.19crp.by:8028/ticket/")
        spec_green = Specialty(id=1, source_id=1, external_id="1", name="Акушер-гинеколог")
        spec_red = Specialty(id=2, source_id=1, external_id="2", name="Хирург")
        doc1 = Doctor(id=1, specialty_id=1, external_id="101", full_name="Иванов И.И.")
        doc2 = Doctor(id=2, specialty_id=2, external_id="202", full_name="Петров П.П.")
        session.add_all([src, spec_green, spec_red, doc1, doc2])
        await session.commit()

    yield session_factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_info_command_text_and_contacts():
    """Verify /info command outputs correct clinic contacts, live queue, and referral rules."""
    mock_msg = AsyncMock()
    await cmd_info(mock_msg)

    assert mock_msg.answer.called
    text = mock_msg.answer.call_args[0][0]
    kb = mock_msg.answer.call_args.kwargs.get("reply_markup")

    # Contacts check
    assert "19-я центральная районная поликлиника" in text
    assert "8 (017) 352-65-81" in text
    assert "8 (017) 355-65-82" in text
    assert "8 (025) 501-30-85" in text

    # Live queue check
    assert "БЕЗ ТАЛОНОВ (Живая очередь)" in text
    assert "Травматолог / Хирург" in text
    assert "с 08:00 до 20:00" in text

    # Referrals check
    assert "ТОЛЬКО ПО НАПРАВЛЕНИЮ" in text
    assert "Невролог, Эндокринолог, Уролог" in text

    # Inline buttons check
    button_texts = [
        btn.text for row in kb.inline_keyboard for btn in row
    ]
    assert "📋 Свободные онлайн" in button_texts
    assert "🩺 Подписаться на врача" in button_texts
    assert "🔄 Обновить" in button_texts


def test_main_menu_keyboard_layout():
    """Verify main menu has convenient grid with help, settings, and online tickets buttons."""
    kb = get_main_menu_kb()
    assert len(kb.keyboard) == 3

    row1 = [btn.text for btn in kb.keyboard[0]]
    row2 = [btn.text for btn in kb.keyboard[1]]
    row3 = [btn.text for btn in kb.keyboard[2]]

    assert row1 == ["📅 Свободные талоны онлайн", "🩺 Создать подписку"]
    assert row2 == ["📋 Мои подписки", "ℹ️ Как попасть к врачу / Справка"]
    assert row3 == ["⚙️ Настройки"]


@pytest.mark.asyncio
async def test_settings_and_restart_flow():
    """Verify settings menu presents restart button and restart resets session."""
    from app.bot.handlers.base import cmd_settings, process_restart_bot, cmd_restart

    # 1. /settings shows restart button
    mock_msg = AsyncMock()
    mock_state = AsyncMock()
    await cmd_settings(mock_msg, mock_state)
    assert mock_state.clear.called
    assert mock_msg.answer.called
    assert "Настройки бота" in mock_msg.answer.call_args[0][0]
    inline_kb = mock_msg.answer.call_args.kwargs.get("reply_markup")
    assert any(btn.callback_data == "restart_bot" for row in inline_kb.inline_keyboard for btn in row)

    # 2. Clicking restart callback
    mock_cb = AsyncMock()
    mock_cb.data = "restart_bot"
    mock_cb.message = AsyncMock()
    mock_cb.answer = AsyncMock()
    mock_state.reset_mock()
    await process_restart_bot(mock_cb, mock_state)
    assert mock_state.clear.called
    assert mock_cb.message.answer.called
    assert "Бот успешно перезапущен" in mock_cb.message.answer.call_args[0][0]

    # 3. /restart command
    mock_restart_msg = AsyncMock()
    mock_state.reset_mock()
    await cmd_restart(mock_restart_msg, mock_state)
    assert mock_state.clear.called
    assert "Бот успешно перезапущен" in mock_restart_msg.answer.call_args[0][0]



def test_specialty_status_labels_formatting():
    """Verify green/red status badges for specialties."""
    # Green status when tickets exist
    assert format_specialty_button_label("Акушер-гинеколог", 431) == "🟢 Акушер-гинеколог (431)"
    assert format_specialty_button_label("Диспансерный кабинет", 577) == "🟢 Диспансерный кабинет (577)"

    # Red status when 0 tickets, with contextual notes
    assert format_specialty_button_label("Хирург", 0) == "🔴 Хирург (живая очередь)"
    assert format_specialty_button_label("Травматолог", 0) == "🔴 Травматолог (живая очередь)"
    assert format_specialty_button_label("Невролог", 0) == "🔴 Невролог (по направлению)"
    assert format_specialty_button_label("Уролог", 0) == "🔴 Уролог (по направлению)"
    assert format_specialty_button_label("Эндокринолог", 0) == "🔴 Эндокринолог (по направлению)"
    assert format_specialty_button_label("Врач общей практики", 0) == "🔴 Врач общей практики (запись по тел. 352-65-81)"


@pytest.mark.asyncio
async def test_specialty_zero_tickets_notice_and_watcher(info_test_db):
    """Verify selecting a specialty with 0 online tickets shows the paused notice and watcher button."""
    with patch("app.bot.handlers.base.AsyncSessionLocal", new=info_test_db):
        mock_cb = AsyncMock()
        mock_cb.data = "viewspec_2"  # Хирург (0 tickets)
        mock_cb.message = AsyncMock()

        await process_view_specialty(mock_cb)

        assert mock_cb.message.edit_text.called
        call_text = mock_cb.message.edit_text.call_args[0][0]
        call_kb = mock_cb.message.edit_text.call_args.kwargs.get("reply_markup")

        assert "Поликлиника временно приостановила интернет-запись" in call_text
        assert "8 (017) 352-65-81" in call_text

        btn_texts = [btn.text for row in call_kb.inline_keyboard for btn in row]
        assert "🔔 Уведомить, когда появятся талоны онлайн" in btn_texts
        assert "🔙 К выбору направлений" in btn_texts


@pytest.mark.asyncio
async def test_watch_specialty_subscription_creation(info_test_db):
    """Verify clicking watch button activates resume watcher subscription."""
    with patch("app.bot.handlers.base.AsyncSessionLocal", new=info_test_db):
        mock_cb = AsyncMock()
        mock_cb.data = "watch_spec_2"  # Хирург
        mock_cb.from_user.id = 555666
        mock_cb.from_user.username = "patient555"
        mock_cb.message = AsyncMock()

        await process_watch_specialty(mock_cb)

        assert mock_cb.message.edit_text.called
        text = mock_cb.message.edit_text.call_args[0][0]
        assert "Сторож возобновления активирован" in text

        # Check subscription in DB
        async with info_test_db() as session:
            sub = await session.scalar(
                select(Subscription)
                .join(User)
                .where(User.telegram_id == 555666, Subscription.specialty_id == 2)
            )
            assert sub is not None
            assert sub.doctor_id is None
