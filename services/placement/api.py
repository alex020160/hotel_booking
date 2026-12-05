from datetime import date
from typing import Annotated, Literal
from uuid import UUID
from fastapi import Depends, Request, Query, Header, Response
from common.config import ACCESS_URL
from common.schemas import NewBooking, NewRoom, EditRoom, Availability
from common.web import make_app, bearer, role, service_only
from common.transport import internal
from common.errors import Problem
from common.database import ready
from services.placement import application as a

app = make_app('placement')

@app.get('/ready')
def readiness():
    return ready(a.factory, 'placement')
Limit = Annotated[int, Query(ge=1,le=100)]
Offset = Annotated[int, Query(ge=0)]
Status = Literal['confirmed','cancelled']

def actor(request: Request):
    response = internal(ACCESS_URL,'POST','/internal/v1/introspect',{'token':bearer(request)})
    if response.status_code == 401:
        raise Problem(401,'SESSION_INVALID','Сеанс завершён или пользователь заблокирован')
    if response.status_code != 200:
        raise Problem(503,'DEPENDENCY_UNAVAILABLE','Не удалось проверить доступ')
    return response.json()

def admin(context=Depends(actor)):
    role(context,'admin')
    return context

@app.get('/api/v1/hotels')
def hotels(limit:Limit=20, offset:Offset=0, context=Depends(actor)):
    return a.hotels(limit,offset)

@app.get('/api/v1/hotels/{hotel_id}/categories')
def categories(hotel_id:UUID,limit:Limit=20,offset:Offset=0,context=Depends(actor)):
    return a.categories(hotel_id,limit,offset)

@app.get('/api/v1/hotels/{hotel_id}/rooms')
def rooms(hotel_id:UUID,limit:Limit=20,offset:Offset=0,include_inactive:bool=False,context=Depends(actor)):
    if include_inactive:
        role(context,'admin')
    return a.rooms(hotel_id,limit,offset,inactive=include_inactive)

@app.get('/api/v1/availability')
def availability(hotel_id:UUID,check_in:date,check_out:date,guest_count:Annotated[int,Query(ge=1,le=32767)],category_id:UUID|None=None,limit:Limit=20,offset:Offset=0,context=Depends(actor)):
    return a.rooms(hotel_id,limit,offset,start=check_in,end=check_out,count=guest_count,category_id=category_id)

@app.post('/api/v1/bookings',status_code=201)
def create_booking(data:NewBooking,response:Response,key:Annotated[UUID,Header(alias='Idempotency-Key')],context=Depends(actor)):
    result,status = a.create_booking(data,key,context)
    response.status_code = status
    return result

@app.get('/api/v1/me/bookings')
def my_bookings(limit:Limit=20,offset:Offset=0,status:Status|None=None,context=Depends(actor)):
    return a.bookings(context,status=status,limit=limit,offset=offset)

@app.get('/api/v1/bookings/{booking_id}')
def booking(booking_id:UUID,context=Depends(actor)):
    return a.booking(booking_id,context)

@app.get('/api/v1/hotels/{hotel_id}/bookings')
def hotel_bookings(hotel_id:UUID,limit:Limit=20,offset:Offset=0,status:Status|None=None,from_date:date|None=None,to_date:date|None=None,context=Depends(actor)):
    role(context,'staff','admin')
    return a.bookings(context,hotel_id,status,from_date,to_date,limit,offset)

@app.post('/api/v1/bookings/{booking_id}/cancel')
def cancel(booking_id:UUID,context=Depends(actor)):
    return a.cancel_booking(booking_id,context)

@app.post('/api/v1/rooms',status_code=201)
def create_room(data:NewRoom,context=Depends(admin)):
    return a.create_room(data)

@app.patch('/api/v1/rooms/{room_id}')
def edit_room(room_id:UUID,data:EditRoom,context=Depends(admin)):
    return a.edit_room(room_id,description=data.description)

@app.patch('/api/v1/rooms/{room_id}/availability')
def active(room_id:UUID,data:Availability,context=Depends(admin)):
    return a.edit_room(room_id,active=data.is_active)

@app.get('/internal/v1/hotels/{hotel_id}',dependencies=[Depends(service_only)])
def internal_hotel(hotel_id:UUID):
    return a.internal_hotel(hotel_id)
