from datetime import datetime, date
from uuid import UUID, uuid4
from sqlalchemy import String, CHAR, Text, Boolean, DateTime, Date, SmallInteger, ForeignKey, ForeignKeyConstraint, CheckConstraint, UniqueConstraint, Enum, Index, func, text
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

class Base(DeclarativeBase):
    pass

class Hotel(Base):
    __tablename__ = 'hotels'
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(120))
    timezone: Mapped[str] = mapped_column(String(64))

class Category(Base):
    __tablename__ = 'categories'
    __table_args__ = (UniqueConstraint('hotel_id','name'), UniqueConstraint('id','hotel_id'), CheckConstraint('capacity > 0',name='capacity_positive'))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    hotel_id: Mapped[UUID] = mapped_column(ForeignKey('hotels.id'))
    name: Mapped[str] = mapped_column(String(80))
    capacity: Mapped[int] = mapped_column(SmallInteger)

class Room(Base):
    __tablename__ = 'rooms'
    __table_args__ = (ForeignKeyConstraint(['category_id','hotel_id'], ['categories.id','categories.hotel_id']), UniqueConstraint('hotel_id','code'), Index('ix_rooms_hotel_category','hotel_id','category_id'))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    hotel_id: Mapped[UUID] = mapped_column(ForeignKey('hotels.id'))
    category_id: Mapped[UUID] = mapped_column()
    code: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(Text, default='')
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

class Booking(Base):
    __tablename__ = 'bookings'
    __table_args__ = (UniqueConstraint('created_by','request_key',name='uq_booking_command'), CheckConstraint('check_out > check_in',name='booking_period'), CheckConstraint('guest_count > 0',name='guests_positive'), CheckConstraint("(status='confirmed' AND cancelled_at IS NULL) OR (status='cancelled' AND cancelled_at IS NOT NULL)",name='cancelled_state'), Index('ix_booking_guest_created','guest_id','created_at','id'), ExcludeConstraint(('room_id','='),(text("daterange(check_in,check_out,'[)')"),'&&'),where=text("status='confirmed'"),name='bookings_no_overlap',using='gist'))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    room_id: Mapped[UUID] = mapped_column(ForeignKey('rooms.id'))
    guest_id: Mapped[UUID] = mapped_column()
    created_by: Mapped[UUID] = mapped_column()
    check_in: Mapped[date] = mapped_column(Date)
    check_out: Mapped[date] = mapped_column(Date)
    guest_count: Mapped[int] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(Enum('confirmed','cancelled',name='booking_status'), default='confirmed', server_default='confirmed')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    request_key: Mapped[UUID] = mapped_column()
    request_hash: Mapped[str] = mapped_column(CHAR(64))
