from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from common.errors import Problem

def today(hotel):
    return datetime.now(ZoneInfo(hotel.timezone)).date()

def period(hotel, start, end):
    local = today(hotel)
    if start < local or not 1 <= (end-start).days <= 30 or end > local+timedelta(days=365):
        raise Problem(422, 'INVALID_PERIOD', 'Заезд от текущей даты; 1–30 ночей; выезд в пределах 365 дней')

def hotel_access(context, hotel_id):
    if context['role'] == 'staff' and str(hotel_id) not in context['hotel_ids']:
        raise Problem(403, 'HOTEL_FORBIDDEN', 'Отель не назначен сотруднику')

def booking_access(context, booking, hotel_id):
    own = str(booking.guest_id) == context['user_id']
    assigned = context['role'] == 'staff' and str(hotel_id) in context['hotel_ids']
    if not (own or assigned or context['role'] == 'admin'):
        raise Problem(404, 'BOOKING_NOT_FOUND', 'Бронирование недоступно')
