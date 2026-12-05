from datetime import datetime
from uuid import UUID, uuid4
from sqlalchemy import String, CHAR, Text, Boolean, DateTime, ForeignKey, CheckConstraint, Enum, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

class Base(DeclarativeBase):
    pass

class User(Base):
    __tablename__ = 'users'
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    login: Mapped[str] = mapped_column(String(80), unique=True)
    display_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Enum('guest','staff','admin',name='user_role'))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

class StaffHotel(Base):
    __tablename__ = 'staff_hotels'
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'), primary_key=True)
    hotel_id: Mapped[UUID] = mapped_column(primary_key=True)

class SessionRecord(Base):
    __tablename__ = 'sessions'
    __table_args__ = (CheckConstraint('expires_at > created_at', name='session_period'),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'), index=True)
    token_hash: Mapped[str] = mapped_column(CHAR(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
