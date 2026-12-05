from sqlalchemy import select, func
from services.access.models import User, StaffHotel, SessionRecord

def user_by_login(s, login):
    return s.scalar(select(User).where(User.login == login))

def user_by_id(s, uid, lock=False):
    statement = select(User).where(User.id == uid)
    return s.scalar(statement.with_for_update() if lock else statement)

def hotel_ids(s, uid):
    return list(s.scalars(select(StaffHotel.hotel_id).where(StaffHotel.user_id == uid)))

def session_user(s, digest, now):
    return s.scalar(select(User).join(SessionRecord, SessionRecord.user_id == User.id).where(SessionRecord.token_hash == digest, SessionRecord.expires_at > now, User.is_active.is_(True)))

def active_admins(s):
    return s.scalar(select(func.count()).select_from(User).where(User.role == 'admin', User.is_active.is_(True)))

def user_page(s, limit, offset):
    return list(s.scalars(select(User).order_by(User.login, User.id).limit(limit).offset(offset))), s.scalar(select(func.count()).select_from(User))

def public_user(u):
    return {k: getattr(u, k) for k in ['id','login','display_name','role','is_active','created_at']}
