from collections import defaultdict
from typing import List
from app.models.models import Ticket, Doctor, Specialty
from app.core.config import settings

def format_doctor_tickets(doctor: Doctor, tickets: List[Ticket], total_count: int) -> str:
    text = f"👨‍⚕️ <b>Врач:</b> {doctor.full_name}\n"
    text += f"🩺 <b>Направление:</b> {doctor.specialty.name if doctor.specialty else 'Врач общей практики'}\n\n"
    
    booking_url = f"https://talon.by/policlinic/{settings.CLINIC_SLUG}/order/0/{doctor.external_id}" if getattr(doctor, "external_id", None) else settings.CLINIC_BASE_URL
    
    if not tickets:
        text += "📅 На выбранный период талонов нет.\n\n"
        text += f"🔗 Записаться на Talon.by: {booking_url}"
        return text
        
    text += f"📅 <b>Свободные талоны (Всего: {total_count}):</b>\n"
    
    grouped = defaultdict(list)
    for t in tickets:
        grouped[t.date.strftime('%d.%m (%a)')].append(t.time.strftime('%H:%M'))
        
    for date, times in grouped.items():
        text += f"   ▪️ {date}: {', '.join(times)}\n"
        
    text += f"\n🔗 Записаться на Talon.by: {booking_url}"
    return text

def format_specialty_tickets(specialty: Specialty, tickets: List[Ticket], total_count: int) -> str:
    text = f"🩺 <b>Свободные талоны: {specialty.name}</b> (Всего: {total_count})\n\n"
    
    booking_url = f"https://talon.by/policlinic/{settings.CLINIC_SLUG}/order/{specialty.external_id}" if getattr(specialty, "external_id", None) else settings.CLINIC_BASE_URL
    
    if not tickets:
        text += "📅 На выбранный период талонов нет.\n\n"
        text += f"🔗 Записаться на Talon.by: {booking_url}"
        return text
        
    by_doc = defaultdict(list)
    for t in tickets:
        by_doc[t.doctor.full_name].append(t)
        
    for doc_name, doc_tickets in by_doc.items():
        text += f"👨‍⚕️ {doc_name}:\n"
        grouped = defaultdict(list)
        for t in doc_tickets:
            grouped[t.date.strftime('%d.%m (%a)')].append(t.time.strftime('%H:%M'))
            
        for date, times in grouped.items():
            text += f"   ▪️ {date}: {', '.join(times)}\n"
        text += "\n"
        
    text += f"🔗 Записаться на Talon.by: {booking_url}"
    return text
