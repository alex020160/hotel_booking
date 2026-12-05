import hashlib
import json
from datetime import datetime, timezone
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from common.config import ACCESS_URL
from common.database import session_factory, transaction
from common.errors import Problem
from common.transport import internal
from services.placement.models import Hotel, Category, Room, Booking
from services.placement import queries as q, rules

factory = session_factory('placement')

def hotels(limit, offset):
    with transaction(factory) as s:
        return q.page(s,select(Hotel).order_by(Hotel.name,Hotel.id),limit,offset,lambda row:{k:getattr(row[0],k) for k in ['id','name','timezone']})

def categories(hid, limit, offset):
    with transaction(factory) as s:
        q.hotel(s,hid)
        return q.page(s,select(Category).where(Category.hotel_id==hid).order_by(Category.name,Category.id),limit,offset,lambda row:{k:getattr(row[0],k) for k in ['id','hotel_id','name','capacity']})

def rooms(hid, limit, offset, inactive=False, start=None, end=None, count=1, category_id=None):
    with transaction(factory) as s:
        hotel = q.hotel(s,hid)
        if start is not None:
            rules.period(hotel,start,end)
        if category_id:
            cat = s.get(Category, category_id)
            if not cat or cat.hotel_id != hid:
                raise Problem(422,'INVALID_CATEGORY','Категория не принадлежит отелю')
        return q.available_rooms(s,hid,start,end,count,category_id,inactive,limit,offset)

def internal_hotel(hid):
    with transaction(factory) as s:
        return {'id':q.hotel(s,hid).id}

def booking(uid, context):
    with transaction(factory) as s:
        value = q.booking(s,uid)
        room = q.room(s,value.room_id)
        rules.booking_access(context,value,room.hotel_id)
        return q.booking_data(s,value)

def bookings(context, hid=None, status=None, start=None, end=None, limit=20, offset=0):
    if (start is None) != (end is None) or (start is not None and start >= end):
        raise Problem(422,'INVALID_PERIOD','Укажите корректные обе границы периода')
    with transaction(factory) as s:
        if hid:
            q.hotel(s,hid)
            rules.hotel_access(context,hid)
        return q.booking_page(s,context,hid,status,start,end,limit,offset)

def replay(s, found, context, fingerprint):
    rules.booking_access(context,found,q.room(s,found.room_id).hotel_id)
    if found.request_hash != fingerprint:
        raise Problem(409,'IDEMPOTENCY_KEY_REUSED','Ключ уже использован для других данных')
    return q.booking_data(s,found), 200

def create_booking(data, key, context):
    if context['role'] == 'guest':
        if data.guest_id and str(data.guest_id) != context['user_id']:
            raise Problem(403,'GUEST_MISMATCH','Гость может бронировать только на себя')
        guest_id = UUID(context['user_id'])
    else:
        if data.guest_id is None:
            raise Problem(422,'GUEST_REQUIRED','Выберите получателя бронирования')
        guest_id = data.guest_id
    author = UUID(context['user_id'])
    values = {**data.model_dump(mode='json'),'guest_id':str(guest_id)}
    fingerprint = hashlib.sha256(json.dumps(values,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    with transaction(factory) as s:
        found = q.command(s,author,key)
        if found:
            return replay(s,found,context,fingerprint)
        rules.hotel_access(context,q.room(s,data.room_id).hotel_id)
    if context['role'] != 'guest':
        result = internal(ACCESS_URL,'GET',f'/internal/v1/users/{guest_id}')
        if result.status_code != 200 or not result.json()['is_active']:
            raise Problem(422,'INVALID_GUEST','Выберите активную учётную запись')
    try:
        with transaction(factory) as s:
            room = q.room(s,data.room_id,lock=True)
            found = q.command(s,author,key)
            if found:
                return replay(s,found,context,fingerprint)
            rules.hotel_access(context,room.hotel_id)
            if not room.is_active:
                raise Problem(409,'ROOM_INACTIVE','Номер отключён')
            rules.period(q.hotel(s,room.hotel_id),data.check_in,data.check_out)
            if data.guest_count > s.get(Category,room.category_id).capacity:
                raise Problem(422,'CAPACITY_EXCEEDED','Превышена вместимость номера')
            value = Booking(room_id=room.id,guest_id=guest_id,created_by=author,check_in=data.check_in,check_out=data.check_out,guest_count=data.guest_count,request_key=key,request_hash=fingerprint)
            s.add(value)
            s.flush()
            output = q.booking_data(s,value)
        return output,201
    except IntegrityError as exc:
        constraint = getattr(exc.orig.diag,'constraint_name','')
        if constraint == 'uq_booking_command':
            with transaction(factory) as s:
                found = q.command(s,author,key)
                if found:
                    return replay(s,found,context,fingerprint)
        if getattr(exc.orig,'sqlstate',None) == '23P01':
            raise Problem(409,'ROOM_BUSY','Номер уже занят на выбранный период') from None
        raise

def cancel_booking(bid, context):
    with transaction(factory) as s:
        value = q.booking(s,bid)
        rid = value.room_id
        rules.booking_access(context,value,q.room(s,rid).hotel_id)
    with transaction(factory) as s:
        room = q.room(s,rid,lock=True)
        value = q.booking(s,bid,lock=True)
        rules.booking_access(context,value,room.hotel_id)
        if value.status == 'cancelled':
            return q.booking_data(s,value)
        if value.check_in <= rules.today(q.hotel(s,room.hotel_id)):
            raise Problem(409,'CANCELLATION_CLOSED','Срок отмены истёк')
        value.status = 'cancelled'
        value.cancelled_at = datetime.now(timezone.utc)
        s.flush()
        return q.booking_data(s,value)

def create_room(data):
    try:
        with transaction(factory) as s:
            q.hotel(s,data.hotel_id)
            cat = s.get(Category,data.category_id)
            if not cat or cat.hotel_id != data.hotel_id:
                raise Problem(422,'INVALID_CATEGORY','Категория не принадлежит отелю')
            value = Room(**data.model_dump())
            s.add(value)
            s.flush()
            return q.room_data(s,value)
    except IntegrityError:
        raise Problem(409,'ROOM_CODE_EXISTS','Обозначение номера уже занято') from None

def edit_room(rid, description=None, active=None):
    with transaction(factory) as s:
        room = q.room(s,rid,lock=True)
        if active is False:
            today = rules.today(q.hotel(s,room.hotel_id))
            busy = s.scalar(select(Booking.id).where(Booking.room_id==rid,Booking.status=='confirmed',Booking.check_out>today).limit(1))
            if busy:
                raise Problem(409,'ROOM_HAS_BOOKINGS','У номера есть действующие бронирования')
        if active is not None:
            room.is_active = active
        if description is not None:
            room.description = description
        s.flush()
        return q.room_data(s,room)
