import os
import sys
import hashlib
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid5, NAMESPACE_DNS
from sqlalchemy import select
from common.database import session_factory, transaction
from services.access.models import User, StaffHotel
from services.placement.models import Hotel, Category, Room, Booking

def key(name):
    return uuid5(NAMESPACE_DNS,'course.hotel.'+name)

def seed_access(load=False):
    from argon2 import PasswordHasher
    password = os.environ.get('DEMO_PASSWORD')
    if not password or len(password)<12:
        raise RuntimeError('Set DEMO_PASSWORD (at least 12 characters)')
    hashed = PasswordHasher(time_cost=2,memory_cost=19456,parallelism=1).hash(password)
    factory=session_factory('access')
    with transaction(factory) as s:
        users=[('admin','Администратор','admin'),('staff','Сотрудник отеля','staff'),('guest','Анна Иванова','guest'),('guest2','Павел Смирнов','guest')]
        if load:users += [(f'load{i:04}','Учебная запись '+str(i),'guest') for i in range(996)]
        for login,name,role in users:
            uid=key('user.'+login)
            if not s.get(User,uid):s.add(User(id=uid,login=login,display_name=name,role=role,password_hash=hashed))
        s.flush()
        if not s.get(StaffHotel,(key('user.staff'),key('hotel.1'))):
            s.add(StaffHotel(user_id=key('user.staff'),hotel_id=key('hotel.1')))
    factory.kw['bind'].dispose()

def seed_placement(load=False):
    factory=session_factory('placement')
    with transaction(factory) as s:
        for h,name in [(1,'Север'),(2,'Волга')]:
            hid=key(f'hotel.{h}')
            if not s.get(Hotel,hid):s.add(Hotel(id=hid,name=name,timezone='Europe/Moscow'))
            s.flush()
            for c,label,capacity in [(1,'Стандарт',2),(2,'Семейный',4)]:
                cid=key(f'category.{h}.{c}')
                if not s.get(Category,cid):s.add(Category(id=cid,hotel_id=hid,name=label,capacity=capacity))
            s.flush()
            for n in range(1,51):
                rid=key(f'room.{h}.{n}')
                if not s.get(Room,rid):s.add(Room(id=rid,hotel_id=hid,category_id=key(f'category.{h}.{1 if n<=40 else 2}'),code=str(100+n),description='Двухместный номер' if n<=40 else 'Семейный номер'))
        s.flush()
    if load:
        # A separate transaction per room keeps fixture loading within DB deadlines.
        local=datetime.now(timezone.utc).date()
        for h in [1,2]:
            for n in range(1,51):
                with transaction(factory) as s:
                    for j in range(100):
                        name=f'load.{h}.{n}.{j}'
                        if not s.get(Booking,key(name)):
                            start=local-timedelta(days=300-2*j)
                            payload={'room_id':str(key(f'room.{h}.{n}')),'guest_id':str(key('user.guest')),'check_in':str(start),'check_out':str(start+timedelta(days=1)),'guest_count':1}
                            fingerprint=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':')).encode()).hexdigest()
                            s.add(Booking(id=key(name),room_id=key(f'room.{h}.{n}'),guest_id=key('user.guest'),created_by=key('user.admin'),check_in=start,check_out=start+timedelta(days=1),guest_count=1,status='confirmed',request_key=key(name+'.command'),request_hash=fingerprint,created_at=datetime.now(timezone.utc)-timedelta(days=300-j)))
    factory.kw['bind'].dispose()

if __name__=='__main__':
    service=sys.argv[1]
    (seed_access if service=='access' else seed_placement)('--load' in sys.argv)
