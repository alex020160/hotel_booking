import hashlib
import secrets
import unicodedata
from contextlib import contextmanager
from threading import BoundedSemaphore
from datetime import datetime, timedelta, timezone
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from sqlalchemy import delete, text
from sqlalchemy.exc import IntegrityError
from common.config import PLACEMENT_URL
from common.database import session_factory, transaction
from common.errors import Problem
from common.transport import internal
from common.context import remaining
from common.schemas import NewUser, Role
from services.access.models import User, StaffHotel, SessionRecord
from services.access import queries as q

factory = session_factory('access')
passwords = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
dummy_hash = passwords.hash(secrets.token_urlsafe(24))
ADMIN_LOCK = 9030401
password_slots = BoundedSemaphore(2)


@contextmanager
def password_work():
    if not password_slots.acquire(timeout=min(.25, remaining())):
        raise Problem(503, 'AUTH_BUSY', 'Сервис входа занят. Повторите позже.', {'Retry-After': '1'})
    try:
        yield
    finally:
        password_slots.release()

def normalize(login):
    result = unicodedata.normalize('NFKC', login).strip().casefold()
    if not result or len(result) > 80 or any(unicodedata.category(c).startswith('C') for c in result):
        raise Problem(422, 'INVALID_LOGIN', 'Недопустимый логин')
    return result

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def context_for(token):
    with transaction(factory) as s:
        user = q.session_user(s, digest(token), datetime.now(timezone.utc))
        if not user:
            raise Problem(401, 'SESSION_INVALID', 'Сеанс завершён или пользователь заблокирован')
        return {'user_id': str(user.id), 'role': user.role, 'hotel_ids': [str(h) for h in q.hotel_ids(s, user.id)]}

def login(data):
    with transaction(factory) as s:
        user = q.user_by_login(s, normalize(data.login))
        saved = user.password_hash if user else dummy_hash
        uid = user.id if user else None
    # Argon2 runs without holding a pooled DB connection.
    with password_work():
        try:
            valid = passwords.verify(saved, data.password)
        except (VerificationError, InvalidHashError):
            valid = False
    with transaction(factory) as s:
        user = q.user_by_id(s, uid, lock=True) if uid else None
        if not valid or not user or not user.is_active or user.password_hash != saved:
            raise Problem(401, 'LOGIN_FAILED', 'Неверные учётные данные')
        now = datetime.now(timezone.utc)
        s.execute(delete(SessionRecord).where(SessionRecord.user_id == user.id, SessionRecord.expires_at <= now))
        token = secrets.token_urlsafe(32)
        s.add(SessionRecord(user_id=user.id, token_hash=digest(token), expires_at=now+timedelta(minutes=30)))
    return {'access_token': token, 'token_type': 'bearer', 'expires_in': 1800}, user.role


def register_guest(data):
    # The public request has no role field; privilege assignment stays administrative.
    return create_user(NewUser(**data.model_dump(), role=Role.guest))


def logout(token):
    with transaction(factory) as s:
        s.execute(delete(SessionRecord).where(SessionRecord.token_hash == digest(token)))
    return {'status': 'logged_out'}


def profile(token):
    with transaction(factory) as s:
        user = q.session_user(s, digest(token), datetime.now(timezone.utc))
        if not user:
            raise Problem(401, 'SESSION_INVALID', 'Сеанс завершён или пользователь заблокирован')
        return {**q.public_user(user), 'hotel_ids': [str(h) for h in q.hotel_ids(s, user.id)]}

def users(limit, offset):
    with transaction(factory) as s:
        rows, total = q.user_page(s, limit, offset)
        return {'items': [q.public_user(u) for u in rows], 'total': total, 'limit': limit, 'offset': offset}

def create_user(data):
    with password_work():
        hashed = passwords.hash(data.password)
    try:
        with transaction(factory) as s:
            user = User(login=normalize(data.login), display_name=data.display_name, password_hash=hashed, role=data.role.value)
            s.add(user)
            s.flush()
            return q.public_user(user)
    except IntegrityError as exc:
        if getattr(exc.orig.diag, 'constraint_name', '') == 'users_login_key':
            raise Problem(409, 'LOGIN_EXISTS', 'Логин уже занят') from None
        raise

def find_guest(login):
    with transaction(factory) as s:
        user = q.user_by_login(s, normalize(login))
        return {'items': [{'id':user.id,'display_name':user.display_name}] if user and user.is_active else []}

def get_internal_user(uid):
    with transaction(factory) as s:
        user = q.user_by_id(s, uid)
        if not user:
            raise Problem(404, 'USER_NOT_FOUND', 'Учётная запись не найдена')
        return {'id': user.id, 'is_active': user.is_active}

def change_user(uid, new_role=None, block=False, unblock=False):
    with transaction(factory) as s:
        s.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': ADMIN_LOCK})
        user = q.user_by_id(s, uid, lock=True)
        if not user:
            raise Problem(404, 'USER_NOT_FOUND', 'Учётная запись не найдена')
        loses_admin = block or (new_role is not None and new_role != 'admin')
        if user.is_active and user.role == 'admin' and loses_admin and q.active_admins(s) <= 1:
            raise Problem(409, 'LAST_ACTIVE_ADMIN', 'Должен остаться активный администратор')
        if block:
            user.is_active = False
            s.execute(delete(SessionRecord).where(SessionRecord.user_id == uid))
        elif unblock:
            user.is_active = True
        elif new_role is not None:
            user.role = new_role
            if new_role != 'staff':
                s.execute(delete(StaffHotel).where(StaffHotel.user_id == uid))
        s.flush()
        return q.public_user(user)


def assigned_hotels(uid):
    with transaction(factory) as s:
        user = q.user_by_id(s, uid)
        if not user:
            raise Problem(404, 'USER_NOT_FOUND', 'Учётная запись не найдена')
        if user.role != 'staff':
            raise Problem(409, 'STAFF_ROLE_REQUIRED', 'Назначения доступны только сотруднику')
        return {'hotel_ids': q.hotel_ids(s, uid)}

def assign_hotels(uid, ids):
    for hid in ids:
        response = internal(PLACEMENT_URL, 'GET', f'/internal/v1/hotels/{hid}')
        if response.status_code != 200:
            raise Problem(422, 'HOTEL_NOT_FOUND', 'В списке есть неизвестный отель')
    with transaction(factory) as s:
        user = q.user_by_id(s, uid, lock=True)
        if not user:
            raise Problem(404, 'USER_NOT_FOUND', 'Учётная запись не найдена')
        if user.role != 'staff':
            raise Problem(409, 'STAFF_ROLE_REQUIRED', 'Назначения доступны только сотруднику')
        s.execute(delete(StaffHotel).where(StaffHotel.user_id == uid))
        s.add_all(StaffHotel(user_id=uid, hotel_id=hid) for hid in ids)
    return {'hotel_ids': ids}
