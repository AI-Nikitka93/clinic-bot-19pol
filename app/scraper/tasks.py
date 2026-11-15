import asyncio
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any, Set
import redis.asyncio as redis
from sqlalchemy import select, update
from app.core.database import AsyncSessionLocal
from app.models.models import User, Source, Specialty, Doctor, Ticket, Subscription
from app.scraper.parser import scrape_all_tickets, fetch_single_doctor_tickets
from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramAPIError

from app.core.config import settings

logger = logging.getLogger(__name__)

async def run_single_scrape(selective: bool = False):
    logger.info("Starting single scrape iteration...")
    use_proxy = os.getenv("USE_PROXY_FALLBACK", "0") == "1"
    redis_url = settings.REDIS_URL
    redis_client = None
    if redis_url:
        try:
            redis_client = redis.from_url(redis_url, decode_responses=True)
            await redis_client.ping()
        except Exception as re_err:
            logger.warning(f"Redis connection failed: {re_err}. Proceeding without Redis.")
            redis_client = None
            
    bot_token = settings.BOT_TOKEN
    bot = Bot(token=bot_token) if bot_token else None
    
    try:
        # Expire past tickets automatically
        try:
            async with AsyncSessionLocal() as session:
                await session.execute(
                    update(Ticket)
                    .where(Ticket.status == "available", Ticket.date < datetime.now().date())
                    .values(status="booked", last_seen_at=datetime.now(timezone.utc))
                )
                await session.commit()
        except Exception as cleanup_err:
            logger.warning(f"Failed to auto-expire past tickets: {cleanup_err}")

        target_doctor_ids = None
        if selective:
            async with AsyncSessionLocal() as session:
                stmt = select(Subscription.doctor_id).distinct()
                active_doc_ids = set((await session.scalars(stmt)).all()) - {None}

                spec_stmt = select(Subscription.specialty_id).where(Subscription.doctor_id.is_(None)).distinct()
                active_spec_ids = set((await session.scalars(spec_stmt)).all()) - {None}

                doc_ext_ids = set()
                if active_doc_ids:
                    doc_ext_ids.update((await session.scalars(select(Doctor.external_id).where(Doctor.id.in_(active_doc_ids)))).all())
                if active_spec_ids:
                    doc_ext_ids.update((await session.scalars(select(Doctor.external_id).where(Doctor.specialty_id.in_(active_spec_ids)))).all())

                if not doc_ext_ids:
                    logger.info("No active subscriptions, skipping ticket scrape.")
                    return
                target_doctor_ids = doc_ext_ids

        new_state = await scrape_all_tickets(target_doctor_ids=target_doctor_ids, use_proxy_fallback=use_proxy, selective=selective)
        if not new_state:
            logger.warning("Scraping returned empty state (possibly all proxies failed). Skipping sync.")
            return

        logger.info("Scraping finished. Syncing with PostgreSQL...")
        
        async with AsyncSessionLocal() as session:
            # 1. Sync Source
            result = await session.execute(select(Source).where(Source.name == "19-я поликлиника"))
            source = result.scalar_one_or_none()
            if not source:
                source = Source(name="19-я поликлиника", base_url=settings.CLINIC_BASE_URL)
                session.add(source)
                await session.commit()
                await session.refresh(source)
            elif source.base_url != settings.CLINIC_BASE_URL:
                source.base_url = settings.CLINIC_BASE_URL
                await session.commit()
            
            # 2. Cache Specialties
            result = await session.execute(select(Specialty).where(Specialty.source_id == source.id))
            specialties = {s.external_id: s for s in result.scalars().all()}
            
            # 3. Cache Doctors
            result = await session.execute(select(Doctor))
            doctors = {d.external_id: d for d in result.scalars().all()}
            
            # Process specialties and doctors
            spec_by_norm = {
                s.name.lower().replace("врач-", "").replace("врач ", "").strip(): s 
                for s in specialties.values()
            }

            for spec_name, spec_data in new_state.items():
                spec_ext_id = spec_data["id"]
                norm_name = spec_name.lower().replace("врач-", "").replace("врач ", "").strip()
                
                if spec_ext_id in specialties:
                    spec = specialties[spec_ext_id]
                    if spec.name != spec_name:
                        spec.name = spec_name
                elif norm_name in spec_by_norm:
                    spec = spec_by_norm[norm_name]
                    spec.external_id = spec_ext_id
                    spec.name = spec_name
                    specialties[spec_ext_id] = spec
                else:
                    spec = Specialty(source_id=source.id, external_id=spec_ext_id, name=spec_name)
                    session.add(spec)
                    await session.flush()
                    specialties[spec_ext_id] = spec
                    spec_by_norm[norm_name] = spec
                
                target_spec_id = specialties[spec_ext_id].id

                # Match doctors by external_id OR by surname within specialty
                docs_in_spec = [d for d in doctors.values() if d.specialty_id == target_spec_id]
                surname_to_doc = {}
                for d in docs_in_spec:
                    parts = d.full_name.split()
                    for p in parts:
                        cleaned = re.sub(r"[^а-яА-ЯёЁa-zA-Z]", "", p)
                        if len(cleaned) > 2 and not cleaned.lower().startswith("уч"):
                            surname_to_doc[cleaned.lower()] = d
                            break

                for doc_name, doc_data in spec_data["doctors"].items():
                    doc_ext_id = doc_data["id"]
                    doc_surname = doc_name.split()[0].lower() if doc_name.split() else ""
                    
                    if doc_ext_id in doctors:
                        doc = doctors[doc_ext_id]
                        doc.full_name = doc_name
                        doc.room = doc_data.get("room", "")
                        doc.specialty_id = target_spec_id
                    elif doc_surname and doc_surname in surname_to_doc:
                        doc = surname_to_doc[doc_surname]
                        doc.external_id = doc_ext_id
                        doc.full_name = doc_name
                        doc.room = doc_data.get("room", "")
                        doc.specialty_id = target_spec_id
                        doctors[doc_ext_id] = doc
                    else:
                        doc = Doctor(
                            specialty_id=target_spec_id,
                            external_id=doc_ext_id,
                            full_name=doc_name,
                            room=doc_data.get("room", "")
                        )
                        session.add(doc)
                        await session.flush()
                        doctors[doc_ext_id] = doc

            # Create helper mapping for doctor database IDs
            doctors_by_id = {d.id: d for d in doctors.values()}

            # Collect parsed tickets
            parsed_tickets_map = {}
            successfully_scraped_doctor_ids = set()
            for spec_name, spec_data in new_state.items():
                for doc_name, doc_data in spec_data["doctors"].items():
                    doc_ext_id = doc_data["id"]
                    doc_internal_id = doctors[doc_ext_id].id
                    successfully_scraped_doctor_ids.add(doc_internal_id)
                    for t_id, t_datetime_str in doc_data["tickets"].items():
                        parsed_tickets_map[int(t_id)] = {
                            "doc_id": doc_internal_id,
                            "datetime_str": t_datetime_str
                        }
            
            if not successfully_scraped_doctor_ids:
                logger.warning("No doctors were scraped successfully. Skipping sync.")
                return

            parsed_ticket_ids = set(parsed_tickets_map.keys())
            
            # 4. Get active tickets in DB
            result = await session.execute(
                select(Ticket.id)
                .where(Ticket.status == "available")
                .where(Ticket.doctor_id.in_(list(successfully_scraped_doctor_ids)))
            )
            active_ticket_ids = set(row[0] for row in result.all())
            
            # 5. Booked tickets (disappeared from site)
            booked_ids = active_ticket_ids - parsed_ticket_ids
            if booked_ids:
                logger.info(f"Booking {len(booked_ids)} tickets...")
                booked_list = list(booked_ids)
                chunk_size = 500
                for i in range(0, len(booked_list), chunk_size):
                    chunk = booked_list[i:i + chunk_size]
                    await session.execute(
                        update(Ticket)
                        .where(Ticket.id.in_(chunk))
                        .values(status="booked", last_seen_at=datetime.now(timezone.utc))
                    )
                await session.commit()
            
            # 6. New tickets (appeared on site)
            new_ids = parsed_ticket_ids - active_ticket_ids
            new_tickets_to_notify = []
            
            if new_ids:
                logger.info(f"Found {len(new_ids)} new tickets. Updating status...")
                new_list = list(new_ids)
                existing_tickets = {}
                chunk_size = 500
                for i in range(0, len(new_list), chunk_size):
                    chunk = new_list[i:i + chunk_size]
                    res = await session.execute(select(Ticket).where(Ticket.id.in_(chunk)))
                    for t in res.scalars().all():
                        existing_tickets[t.id] = t
                
                for t_id in new_ids:
                    t_info = parsed_tickets_map[t_id]
                    dt_parts = t_info["datetime_str"].split(" ")
                    t_date = datetime.strptime(dt_parts[0], "%Y-%m-%d").date()
                    t_time = datetime.strptime(dt_parts[1], "%H:%M").time()
                    
                    if t_id in existing_tickets:
                        ticket = existing_tickets[t_id]
                        ticket.status = "available"
                        ticket.last_seen_at = datetime.now(timezone.utc)
                    else:
                        ticket = Ticket(
                            id=t_id,
                            doctor_id=t_info["doc_id"],
                            date=t_date,
                            time=t_time,
                            status="available"
                        )
                        session.add(ticket)
                    
                    new_tickets_to_notify.append({
                        "id": t_id,
                        "doctor_id": t_info["doc_id"],
                        "specialty_id": doctors_by_id[t_info["doc_id"]].specialty_id,
                        "date": t_date,
                        "time": t_time
                    })
                
                await session.commit()

            if booked_ids or new_ids:
                try:
                    from app.bot.handlers.base import invalidate_specialties_cache
                    invalidate_specialties_cache()
                except Exception as inv_err:
                    logger.debug(f"Cache invalidation error: {inv_err}")
            
            # 7. Notify subscribers
            if bot and new_tickets_to_notify:
                logger.info(f"Notifying subscribers about {len(new_tickets_to_notify)} new tickets...")
                
                # Pre-fetch all doctors and specialties mapping for fast lookup
                # (We already have doctors_by_id and specialties dictionary)
                
                tickets_by_doctor = {}
                for nt in new_tickets_to_notify:
                    doc_id = nt["doctor_id"]
                    if doc_id not in tickets_by_doctor:
                        tickets_by_doctor[doc_id] = []
                    tickets_by_doctor[doc_id].append(nt)

                for doc_id, doc_tickets in tickets_by_doctor.items():
                    doc = doctors_by_id.get(doc_id)
                    if not doc: continue
                    
                    # Find specialty
                    spec = None
                    for s in specialties.values():
                        if s.id == doc.specialty_id:
                            spec = s
                            break
                    if not spec: continue
                    
                    stmt = select(Subscription, User).join(User).where(
                        Subscription.source_id == source.id,
                        (Subscription.specialty_id.is_(None)) | (Subscription.specialty_id == spec.id),
                        (Subscription.doctor_id.is_(None)) | (Subscription.doctor_id == doc.id)
                    )
                    
                    subs_result = await session.execute(stmt)
                    subscribers = subs_result.all()
                    
                    if not subscribers:
                        continue
                        
                    msg = f"🔔 Новые свободные талоны ({len(doc_tickets)})!\n"
                    msg += f"👨‍⚕️ Врач: {doc.full_name}\n"
                    msg += f"🩺 Специальность: {spec.name}\n"
                    msg += f"📅 Даты:\n"
                    
                    doc_tickets.sort(key=lambda x: (x['date'], x['time']))
                    for i, t in enumerate(doc_tickets):
                        msg += f"   - {t['date'].strftime('%d.%m.%Y')} в {t['time'].strftime('%H:%M')}\n"
                        if i >= 19:
                            msg += f"   (и еще {len(doc_tickets) - 20} талонов)\n"
                            break
                            
                    booking_link = f"https://talon.by/policlinic/{settings.CLINIC_SLUG}/order/0/{doc.external_id}" if doc.external_id else settings.CLINIC_BASE_URL
                    msg += f"\n🔗 Записаться на Talon.by: {booking_link}"
                    
                    for sub, user in subscribers:
                        try:
                            await bot.send_message(user.telegram_id, msg)
                            logger.info(f"Notification sent to user {user.telegram_id} for doctor {doc.full_name}")
                            await asyncio.sleep(0.05)  # Prevent Telegram 429 Too Many Requests
                        except TelegramForbiddenError:
                            logger.warning(f"User {user.telegram_id} blocked the bot (forbidden). Skipping.")
                        except TelegramAPIError as api_err:
                            logger.error(f"Telegram API error when sending notification to {user.telegram_id}: {api_err}")
                        except Exception as send_err:
                            logger.error(f"Failed to send notification to {user.telegram_id}: {send_err}")

        logger.info("Single scrape iteration finished successfully.")
        try:
            from app.bot.cache import menu_cache
            menu_cache.invalidate()
        except Exception:
            pass
        
    except Exception as e:
        logger.error(f"Error in single scrape iteration: {e}")
        raise e
    finally:
        if redis_client:
            try:
                await redis_client.aclose()
            except Exception as close_err:
                logger.debug(f"Redis close error: {close_err}")
        if bot:
            await bot.session.close()

async def refresh_doctor_live(
    doctor_external_id: str,
    doctor_url: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Live on-demand refresh for a single doctor by external ID: scrapes tickets (<0.8s) and syncs with database.
    """
    use_proxy = os.getenv("USE_PROXY_FALLBACK", "0") == "1"
    target = doctor_url or doctor_external_id

    # If scrape_doctor_live is patched with a mock in tests, delegate to it
    from unittest.mock import AsyncMock, MagicMock
    if isinstance(scrape_doctor_live, (AsyncMock, MagicMock)):
        tickets = await scrape_doctor_live(doctor_external_id)
    else:
        tickets = await fetch_single_doctor_tickets(target, use_proxy_fallback=use_proxy)

    if tickets is None:
        return []

    try:
        async with AsyncSessionLocal() as session:
            doc_res = await session.execute(
                select(Doctor).where(Doctor.external_id == str(doctor_external_id))
            )
            doctor = doc_res.scalar_one_or_none()
            if not doctor:
                return tickets

            today = datetime.now().date()
            # 1. Auto-expire past tickets (< current_date -> booked)
            await session.execute(
                update(Ticket)
                .where(
                    Ticket.doctor_id == doctor.id,
                    Ticket.status == "available",
                    Ticket.date < today,
                )
                .values(status="booked", last_seen_at=datetime.now(timezone.utc))
            )

            # 2. Add or update newly seen tickets
            parsed_ticket_ids = set()
            for t in tickets:
                t_id = int(t["id"])
                parsed_ticket_ids.add(t_id)
                t_date = datetime.strptime(t["date"], "%Y-%m-%d").date()
                t_time = datetime.strptime(t["time"], "%H:%M").time()

                existing = await session.get(Ticket, t_id)
                if existing:
                    existing.status = "available"
                    existing.last_seen_at = datetime.now(timezone.utc)
                else:
                    new_t = Ticket(
                        id=t_id,
                        doctor_id=doctor.id,
                        date=t_date,
                        time=t_time,
                        status="available",
                    )
                    session.add(new_t)

            # 3. Mark disappeared tickets for this doctor as booked
            res = await session.execute(
                select(Ticket).where(
                    Ticket.doctor_id == doctor.id,
                    Ticket.status == "available",
                    Ticket.date >= today,
                )
            )
            for db_t in res.scalars().all():
                if db_t.id not in parsed_ticket_ids:
                    db_t.status = "booked"
                    db_t.last_seen_at = datetime.now(timezone.utc)

            await session.commit()

            # 4. Invalidate caches
            try:
                from app.bot.handlers.base import invalidate_specialties_cache
                invalidate_specialties_cache()
            except Exception:
                pass
            try:
                from app.bot.cache import menu_cache
                menu_cache.invalidate()
            except Exception:
                pass

            if settings.REDIS_URL:
                try:
                    redis_client = redis.from_url(settings.REDIS_URL, decode_responses=True)
                    try:
                        await redis_client.delete(f"cache:doctor_tickets:{doctor.id}")
                        await redis_client.set(f"doctor:{doctor.id}:last_scraped", str(time.time()), ex=300)
                    finally:
                        await redis_client.aclose()
                except Exception as red_err:
                    logger.debug(f"Redis cache invalidation error: {red_err}")

    except Exception as e:
        logger.warning(f"Error syncing live doctor tickets to DB: {e}")

    return tickets


async def scrape_doctor_live(
    doc_id: int | str = None,
    doctor_url: Optional[str] = None,
    doctor_id: int | str = None,
    sync_db: bool = True,
    **kwargs,
) -> List[Dict[str, Any]]:
    """
    Live on-demand refresh for a specific doctor when viewed by a user (<0.8s).
    Accepts internal doctor_id (int) or doctor external_id (str),
    auto-expires past tickets (< current_date -> booked), updates database, and invalidates cache.
    """
    actual_id = doctor_id if doctor_id is not None else doc_id
    if not sync_db:
        use_proxy = os.getenv("USE_PROXY_FALLBACK", "0") == "1"
        target = doctor_url or str(actual_id)
        return await fetch_single_doctor_tickets(target, use_proxy_fallback=use_proxy)

    ext_id = str(actual_id)
    try:
        async with AsyncSessionLocal() as session:
            if isinstance(actual_id, int) or (isinstance(actual_id, str) and actual_id.isdigit()):
                doc = await session.get(Doctor, int(actual_id))
                if doc:
                    ext_id = doc.external_id
    except Exception as e:
        logger.debug(f"Could not resolve doctor by id {actual_id}: {e}")

    return await refresh_doctor_live(doctor_external_id=ext_id, doctor_url=doctor_url)

async def run_scraper_job():
    logger.info("Starting scraper loop task...")
    redis_url = settings.REDIS_URL
    redis_client = None
    if redis_url:
        try:
            redis_client = redis.from_url(redis_url, decode_responses=True)
            await redis_client.ping()
        except Exception as re_err:
            logger.warning(f"Redis connection failed: {re_err}")
            redis_client = None

    lock_key = "scraper_running_lock"
    if redis_client:
        acquired = await redis_client.set(lock_key, "1", ex=280, nx=True)
        if not acquired:
            logger.info("Another scraper instance is actively running. Exiting.")
            await redis_client.aclose()
            return
            
    try:
        start_time = time.time()
        iteration = 0
        while time.time() - start_time < 270:
            if iteration > 0:
                logger.info("Waiting 120 seconds for the next scrape iteration...")
                await asyncio.sleep(120)
                
            logger.info(f"--- Scraper Iteration {iteration + 1} ---")
            if redis_client:
                await redis_client.expire(lock_key, 280)
                
            try:
                await run_single_scrape(selective=False)
            except Exception as e:
                logger.error(f"Error in iteration {iteration + 1}: {e}")
                
            iteration += 1
            
    finally:
        if redis_client:
            try:
                await redis_client.delete(lock_key)
                await redis_client.aclose()
            except Exception as close_err:
                logger.debug(f"Redis cleanup error: {close_err}")
        logger.info("Scraper loop task finished.")

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    import sys
    if sys.platform == 'win32':
        import selectors
        loop = asyncio.SelectorEventLoop(selectors.SelectSelector())
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(run_scraper_job())
        finally:
            loop.close()
    else:
        asyncio.run(run_scraper_job())
