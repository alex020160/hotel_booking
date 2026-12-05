from sqlalchemy import select, func
from services.placement.models import Hotel, Category, Room, Booking
from common.errors import Problem

def hotel(s, hid):
    value = s.get(Hotel, hid)
    if not value:
        raise Problem(404, 'HOTEL_NOT_FOUND', 'Отель не найден')
    return value

def room(s, rid, lock=False):
    query = select(Room).where(Room.id == rid)
    value = s.scalar(query.with_for_update() if lock else query)
    if not value:
        raise Problem(404, 'ROOM_NOT_FOUND', 'Номер не найден')
    return value

def command(s, uid, key):
    return s.scalar(select(Booking).where(Booking.created_by == uid, Booking.request_key == key))

def booking(s, bid, lock=False):
    query = select(Booking).where(Booking.id == bid)
    value = s.scalar(query.with_for_update() if lock else query)
    if not value:
        raise Problem(404, 'BOOKING_NOT_FOUND', 'Бронирование не найдено')
    return value

def booking_data(s, b):
    result = {k:getattr(b,k) for k in ['id','room_id','guest_id','created_by','check_in','check_out','guest_count','status','created_at','cancelled_at']}
    result['hotel_id'] = s.scalar(select(Room.hotel_id).where(Room.id == b.room_id))
    return result

def room_data(s, room):
    cat = s.get(Category, room.category_id)
    return {**{k:getattr(room,k) for k in ['id','hotel_id','category_id','code','description','is_active']},'category_name':cat.name,'capacity':cat.capacity}

def page(s, statement, limit, offset, mapper):
    total = s.scalar(select(func.count()).select_from(statement.order_by(None).subquery()))
    return {'items':[mapper(row) for row in s.execute(statement.limit(limit).offset(offset)).all()], 'total':total, 'limit':limit,'offset':offset}

def available_rooms(s, hid, start=None, end=None, count=1, category_id=None, inactive=False, limit=20, offset=0):
    query = select(Room, Category).join(Category, Room.category_id == Category.id).where(Room.hotel_id == hid)
    if not inactive:
        query = query.where(Room.is_active.is_(True))
    if category_id:
        query = query.where(Room.category_id == category_id)
    if start is not None:
        busy = select(Booking.id).where(Booking.room_id == Room.id, Booking.status == 'confirmed', func.daterange(Booking.check_in,Booking.check_out,'[)').op('&&')(func.daterange(start,end,'[)'))).exists()
        query = query.where(Category.capacity >= count, ~busy)
    def mapped(row):
        r,c = row
        return {**{k:getattr(r,k) for k in ['id','hotel_id','category_id','code','description','is_active']},'category_name':c.name,'capacity':c.capacity}
    return page(s, query.order_by(Room.code,Room.id), limit, offset, mapped)

def booking_page(s, context, hid=None, status=None, start=None, end=None, limit=20, offset=0):
    query = select(Booking, Room.hotel_id).join(Room, Booking.room_id == Room.id)
    query = query.where(Room.hotel_id == hid) if hid else query.where(Booking.guest_id == context['user_id'])
    if status:
        query = query.where(Booking.status == status)
    if start is not None:
        query = query.where(Booking.check_in < end, Booking.check_out > start)
    return page(s, query.order_by(Booking.created_at.desc(),Booking.id.desc()),limit,offset,lambda row:{**{k:getattr(row[0],k) for k in ['id','room_id','guest_id','created_by','check_in','check_out','guest_count','status','created_at','cancelled_at']},'hotel_id':row[1]})
