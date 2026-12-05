"""Run only against a dedicated seeded stand: RUN_INTEGRATION_TESTS=1 pytest."""
import os
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo
import httpx
import psycopg
import pytest
from jsonschema import Draft202012Validator, FormatChecker
from scripts.seed import key

pytestmark=pytest.mark.skipif(os.getenv('RUN_INTEGRATION_TESTS')!='1',reason='Dedicated integration stand required')
ROOT=Path(__file__).resolve().parents[1]
SPEC=json.loads((ROOT/'openapi.json').read_text(encoding='utf-8'))
BASE=os.getenv('BASE_URL','http://127.0.0.1:8000')
PASSWORD=os.getenv('DEMO_PASSWORD','StudyHotel_2026!')
H1=str(key('hotel.1'));H2=str(key('hotel.2'))
G=str(key('user.guest'));STAFF=str(key('user.staff'));ADMIN=str(key('user.admin'))
TODAY=datetime.now(ZoneInfo('Europe/Moscow')).date()

def db(service):
    return psycopg.connect(os.environ[service.upper()+'_DATABASE_URL'].replace('postgresql+psycopg:','postgresql:'))

class Stand:
    def __init__(self):
        self.bookings=set();self.rooms=set();self.users=set();self.tokens={};self.secrets=[];self.routes=set()
        self.lock=threading.Lock()
    def token(self,login):
        if login not in self.tokens:
            r=self.request('POST','/auth/login',body={'login':login,'password':PASSWORD})
            assert r.status_code==200
            self.tokens[login]=r.json()['access_token'];self.secrets.append(self.tokens[login])
        return self.tokens[login]
    def request(self,method,path,login=None,body=None,command=None,params=None,headers=None):
        h=dict(headers or {})
        if login:h['Authorization']='Bearer '+self.token(login)
        if command:h['Idempotency-Key']=command
        with httpx.Client(timeout=8,trust_env=False) as c:
            r=c.request(method,BASE+'/api/v1'+path,json=body,params=params,headers=h)
        for route,operations in SPEC['paths'].items():
            if re.fullmatch(re.sub(r'\{[^}]+\}',r'[^/]+',route),'/api/v1'+path):
                operation=operations.get(method.lower())
                if operation:
                    assert str(r.status_code) in operation['responses'],(path,r.status_code,r.text)
                    schema=operation['responses'][str(r.status_code)]['content']['application/json']['schema']
                    Draft202012Validator({**schema,'components':SPEC['components']},format_checker=FormatChecker()).validate(r.json())
                    with self.lock:self.routes.add(method+' '+route)
                break
        if r.status_code in [200,201] and method=='POST':
            result=r.json()
            with self.lock:
                if path=='/bookings':self.bookings.add(result['id'])
                elif path=='/rooms':self.rooms.add(result['id'])
                elif path in ['/users','/auth/register']:self.users.add(result['id'])
        return r
    def payload(self,room=1,hotel=1,start=20,nights=2,guest=None):
        result={'room_id':str(key(f'room.{hotel}.{room}')),'check_in':str(TODAY+timedelta(days=start)),'check_out':str(TODAY+timedelta(days=start+nights)),'guest_count':1}
        if guest:result['guest_id']=guest
        return result
    def create(self,body=None,login='guest',command=None):
        return self.request('POST','/bookings',login,body or self.payload(),command or str(uuid4()))

@pytest.fixture(scope='session')
def stand():
    value=Stand()
    yield value
    report=ROOT/'test-results';report.mkdir(exist_ok=True)
    (report/'route-coverage.json').write_text(json.dumps(sorted(value.routes),indent=2),encoding='utf-8')

@pytest.fixture(autouse=True)
def cleanup(stand):
    yield
    with db('placement') as c:
        for bid in stand.bookings:c.execute('DELETE FROM bookings WHERE id=%s',(bid,))
        for rid in stand.rooms:c.execute('DELETE FROM rooms WHERE id=%s',(rid,))
    with db('access') as c:
        c.execute("UPDATE users SET role='admin',is_active=true WHERE id=%s",(ADMIN,))
        for uid in stand.users:
            c.execute('DELETE FROM sessions WHERE user_id=%s',(uid,));c.execute('DELETE FROM staff_hotels WHERE user_id=%s',(uid,));c.execute('DELETE FROM users WHERE id=%s',(uid,))
    stand.bookings.clear();stand.rooms.clear();stand.users.clear();stand.tokens.clear()

def test_login_catalog_and_pagination(stand):
    assert stand.request('POST','/auth/login',body={'login':'guest','password':'wrong'}).status_code==401
    assert stand.request('GET','/hotels').status_code==401
    hotels=stand.request('GET','/hotels','guest').json()
    assert hotels['total']==2
    for hid in [H1,H2]:
        assert stand.request('GET',f'/hotels/{hid}/categories','guest').json()['total']==2
        assert stand.request('GET',f'/hotels/{hid}/rooms','guest').json()['total']==50
    first=stand.request('GET',f'/hotels/{H1}/rooms','guest',params={'limit':1}).json()['items'][0]['id']
    second=stand.request('GET',f'/hotels/{H1}/rooms','guest',params={'limit':1,'offset':1}).json()['items'][0]['id']
    assert first!=second
    assert stand.request('GET','/hotels','guest',params={'limit':101}).status_code==422

def test_create_repeat_conflict_and_card(stand):
    command=str(uuid4());body=stand.payload()
    r=stand.create(body,command=command);assert r.status_code==201
    bid=r.json()['id'];again=stand.create(body,command=command)
    assert again.status_code==200 and again.json()['id']==bid
    changed={**body,'guest_count':2}
    assert stand.create(changed,command=command).json()['code']=='IDEMPOTENCY_KEY_REUSED'
    assert stand.request('GET','/bookings/'+bid,'guest').status_code==200
    assert stand.request('GET','/bookings/'+bid,'guest2').status_code==404
    assert stand.request('GET','/me/bookings','guest').json()['items'][0]['id']==bid
    assert stand.create({**body,'guest_id':str(key('user.guest2'))}).status_code==403

def test_cancel_repeat_and_adjacent_periods(stand):
    command=str(uuid4());body=stand.payload();r=stand.create(body,command=command);bid=r.json()['id']
    adjacent={**body,'check_in':body['check_out'],'check_out':str(TODAY+timedelta(days=24))}
    assert stand.create(adjacent).status_code==201
    first=stand.request('POST','/bookings/'+bid+'/cancel','guest').json()
    second=stand.request('POST','/bookings/'+bid+'/cancel','guest').json()
    assert first['cancelled_at']==second['cancelled_at'] and first['status']=='cancelled'
    assert stand.create(body,command=command).json()['status']=='cancelled'
    assert stand.create(body).status_code==201

@pytest.mark.parametrize('start,nights', [(-1,1),(10,0),(10,-1),(10,31),(365,1)])
def test_period_rules(stand,start,nights):
    assert stand.create(stand.payload(start=start,nights=nights)).status_code==422

def test_availability_and_capacity(stand):
    body=stand.payload();params={k:v for k,v in body.items() if k not in ['room_id']};params['hotel_id']=H1
    result=stand.request('GET','/availability','guest',params=params);assert result.status_code==200
    assert stand.create({**body,'guest_count':3}).status_code==422
    assert stand.create(body).status_code==201
    result=stand.request('GET','/availability','guest',params={**params,'limit':100})
    assert body['room_id'] not in [r['id'] for r in result.json()['items']]
    assert stand.request('GET','/availability','guest',params={**params,'category_id':str(key('category.2.1'))}).status_code==422

def test_staff_scope_and_history(stand):
    lookup=stand.request('GET','/guests','staff',params={'login':'GUEST'});assert lookup.json()['items'][0]['id']==G
    assert stand.create(stand.payload(guest=G),'staff').status_code==201
    assert stand.create(stand.payload(hotel=2,guest=G),'staff').status_code==403
    assert stand.request('GET',f'/hotels/{H1}/bookings','staff').status_code==200
    assert stand.request('GET',f'/hotels/{H2}/bookings','staff').status_code==403
    assert stand.request('GET',f'/hotels/{H1}/bookings','guest').status_code==403
    assert stand.request('GET',f'/hotels/{H1}/bookings','staff',params={'from_date':str(TODAY)}).status_code==422

def test_room_administration(stand):
    body={'hotel_id':H1,'category_id':str(key('category.1.1')),'code':'test-'+uuid4().hex[:8],'description':'Учебный номер'}
    assert stand.request('POST','/rooms','guest',body).status_code==403
    result=stand.request('POST','/rooms','admin',body);assert result.status_code==201
    rid=result.json()['id']
    assert stand.request('POST','/rooms','admin',body).status_code==409
    assert stand.request('PATCH','/rooms/'+rid,'admin',{'description':'Новое описание'}).json()['description']=='Новое описание'
    assert stand.request('PATCH','/rooms/'+rid+'/availability','admin',{'is_active':False}).status_code==200
    assert stand.create({**stand.payload(),'room_id':rid}).status_code==409
    assert stand.request('PATCH','/rooms/'+rid+'/availability','admin',{'is_active':True}).status_code==200
    assert stand.create({**stand.payload(),'room_id':rid}).status_code==201
    assert stand.request('PATCH','/rooms/'+rid+'/availability','admin',{'is_active':False}).status_code==409

def test_user_administration_and_revocation(stand):
    login='test-'+uuid4().hex[:8]
    result=stand.request('POST','/users','admin',{'login':login,'display_name':'Учебная запись','password':PASSWORD,'role':'staff'});assert result.status_code==201
    uid=result.json()['id'];assert stand.request('GET','/users','admin').status_code==200
    assert stand.request('PUT',f'/users/{uid}/hotels','admin',{'hotel_ids':[H1]}).status_code==200
    token=stand.token(login)
    assert stand.request('GET',f'/hotels/{H1}/bookings',login).status_code==200
    assert stand.request('PATCH',f'/users/{uid}/role','admin',{'role':'guest'}).status_code==200
    assert stand.request('GET',f'/hotels/{H1}/bookings',login).status_code==403
    assert stand.request('PUT',f'/users/{uid}/hotels','admin',{'hotel_ids':[H1]}).status_code==409
    assert stand.request('POST',f'/users/{uid}/block','admin').status_code==200
    assert stand.request('GET','/hotels',login).status_code==401
    with db('access') as c:
        assert c.execute('SELECT count(*) FROM staff_hotels WHERE user_id=%s',(uid,)).fetchone()[0]==0
        hashes=c.execute('SELECT password_hash FROM users WHERE id=%s',(uid,)).fetchone()[0]
        assert hashes.startswith('$argon2id$') and PASSWORD not in hashes
        assert not c.execute('SELECT 1 FROM sessions WHERE token_hash=%s',(token,)).fetchone()

def test_last_admin(stand):
    assert stand.request('POST',f'/users/{ADMIN}/block','admin').status_code==409
    assert stand.request('PATCH',f'/users/{ADMIN}/role','admin',{'role':'guest'}).status_code==409

def test_parallel_last_admin_guard(stand):
    import time
    name='test-'+uuid4().hex[:8]
    other=stand.request('POST','/users','admin',{'login':name,'display_name':'Второй администратор','password':PASSWORD,'role':'admin'}).json()['id']
    stand.token('admin');stand.token(name)
    with db('access') as blocker:
        blocker.execute('SELECT pg_advisory_xact_lock(9030401)')
        with ThreadPoolExecutor(max_workers=2) as pool:
            calls=[pool.submit(stand.request,'POST',f'/users/{ADMIN}/block','admin'),pool.submit(stand.request,'POST',f'/users/{other}/block',name)]
            # Both requests authenticate before either administrative transaction proceeds.
            time.sleep(.25)
            blocker.commit()
            replies=[call.result() for call in calls]
    assert sorted(r.status_code for r in replies)==[200,409]
    with db('access') as c:assert c.execute("SELECT count(*) FROM users WHERE role='admin' AND is_active").fetchone()[0]==1

def test_same_codes_in_different_hotels(stand):
    replies=[stand.create(stand.payload(hotel=h)) for h in [1,2]]
    assert all(r.status_code==201 for r in replies)
    assert replies[0].json()['hotel_id']!=replies[1].json()['hotel_id']

def race(function,count):
    barrier=threading.Barrier(count)
    def worker(i):barrier.wait();return function(i)
    with ThreadPoolExecutor(max_workers=count) as pool:return list(pool.map(worker,range(count)))

def test_concurrent_distinct_commands_30_rounds(stand):
    stand.token('guest')
    for iteration in range(30):
        body=stand.payload(room=iteration+1,start=60)
        replies=race(lambda _:stand.create(body),10)
        assert sorted(r.status_code for r in replies)==[201]+[409]*9
        with db('placement') as c:
            assert c.execute("SELECT count(*) FROM bookings WHERE room_id=%s AND check_in=%s AND status='confirmed'",(body['room_id'],body['check_in'])).fetchone()[0]==1

def test_concurrent_same_key(stand):
    stand.token('guest');command=str(uuid4());body=stand.payload()
    replies=race(lambda _:stand.create(body,command=command),10)
    assert sorted(r.status_code for r in replies)==[200]*9+[201]
    assert len({r.json()['id'] for r in replies})==1

def test_same_key_different_rooms(stand):
    stand.token('guest');command=str(uuid4())
    replies=race(lambda i:stand.create(stand.payload(room=i+1),command=command),2)
    assert sorted(r.status_code for r in replies)==[201,409]
    assert [r.json()['code'] for r in replies if r.status_code==409]==['IDEMPOTENCY_KEY_REUSED']

def test_disable_create_race(stand):
    stand.token('admin');stand.token('guest');rid=str(key('room.1.40'))
    try:
        replies=race(lambda i:stand.create(stand.payload(room=40)) if i==0 else stand.request('PATCH','/rooms/'+rid+'/availability','admin',{'is_active':False}),2)
        statuses=[r.status_code for r in replies]
        assert statuses in [[201,409],[409,200]],statuses
    finally:
        stand.request('PATCH','/rooms/'+rid+'/availability','admin',{'is_active':True})

def test_database_constraints(stand):
    body=stand.payload();assert stand.create(body).status_code==201
    with pytest.raises(psycopg.errors.ExclusionViolation):
        with db('placement') as c:
            c.execute("INSERT INTO bookings(id,room_id,guest_id,created_by,check_in,check_out,guest_count,status,request_key,request_hash) VALUES(%s,%s,%s,%s,%s,%s,1,'confirmed',%s,%s)",(uuid4(),body['room_id'],G,G,body['check_in'],body['check_out'],uuid4(),'1'*64))
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with db('placement') as c:
            c.execute('INSERT INTO rooms(id,hotel_id,category_id,code,description,is_active) VALUES(%s,%s,%s,%s,\'\',true)',(uuid4(),H1,key('category.2.1'),'invalid-test'))

def test_rollback_after_insert(stand,monkeypatch):
    from common.schemas import NewBooking
    from services.placement import application as a
    command=uuid4()
    def fail(*args):raise RuntimeError('Test failure before commit')
    monkeypatch.setattr(a.q,'booking_data',fail)
    with pytest.raises(RuntimeError):a.create_booking(NewBooking(**stand.payload()),command,{'user_id':G,'role':'guest','hotel_ids':[]})
    with db('placement') as c:assert c.execute('SELECT count(*) FROM bookings WHERE request_key=%s',(command,)).fetchone()[0]==0

def test_expired_session(stand):
    stand.token('guest')
    with db('access') as c:c.execute("UPDATE sessions SET created_at=now()-interval '2 hours', expires_at=now()-interval '1 hour' WHERE user_id=%s",(G,))
    assert stand.request('GET','/hotels','guest').status_code==401

def test_internal_and_database_isolation(stand):
    assert httpx.get(BASE+'/internal/v1/hotels/'+H1,trust_env=False).status_code==404
    url=os.environ['PLACEMENT_URL']+'/internal/v1/hotels/'+H1
    assert httpx.get(url,trust_env=False).status_code==403
    assert httpx.get(url,headers={'X-Service-Key':os.environ['SERVICE_KEY']},trust_env=False).status_code==200
    dsn=os.environ['PLACEMENT_DATABASE_URL'].replace('postgresql+psycopg:','postgresql:').replace('/placement_db','/access_db')
    with pytest.raises(psycopg.OperationalError):psycopg.connect(dsn,connect_timeout=1)


def registration(login=None):
    return {'login':login or 'test-'+uuid4().hex[:12], 'display_name':' Новый гость ', 'password':PASSWORD}


def test_guest_registration_and_booking(stand):
    body=registration()
    created=stand.request('POST','/auth/register',body=body)
    assert created.status_code==201
    guest=created.json()
    assert guest['role']=='guest' and guest['display_name']=='Новый гость' and guest['is_active']
    assert not {'password','password_hash','access_token'} & guest.keys()
    login=body['login']
    profile=stand.request('GET','/me',login)
    assert profile.status_code==200 and profile.json()['id']==guest['id'] and profile.json()['hotel_ids']==[]
    assert stand.request('GET','/users',login).status_code==403
    assert stand.create(login=login).status_code==201
    assert stand.create(stand.payload(room=2,guest=guest['id']),'staff').status_code==201
    assert stand.request('POST','/auth/register',body={**body,'login':' '+login.upper()+' '}).status_code==409
    with db('access') as c:
        value=c.execute('SELECT password_hash FROM users WHERE id=%s',(guest['id'],)).fetchone()[0]
        assert value.startswith('$argon2id$') and PASSWORD not in value


@pytest.mark.parametrize('change', [
    {'role':'admin'}, {'hotel_ids':[H1]}, {'is_active':False},
    {'display_name':'   '}, {'display_name':'Имя\x00'}, {'password':'too-short'},
    {'password':' '*12}, {'login':'\u200b'}, {'display_name':'\ufb03'*100},
])
def test_registration_rejects_privilege_and_invalid_fields(stand,change):
    assert stand.request('POST','/auth/register',body={**registration(),**change}).status_code==422


def test_parallel_registration_normalized_login(stand):
    body=registration()
    replies=race(lambda i:stand.request('POST','/auth/register',body={**body,'login':body['login'] if i==0 else body['login'].upper()}),2)
    assert sorted(r.status_code for r in replies)==[201,409]
    with db('access') as c:
        assert c.execute('SELECT count(*) FROM users WHERE login=%s',(body['login'],)).fetchone()[0]==1


def test_logout_revokes_only_current_session(stand):
    first=stand.token('guest')
    second=stand.request('POST','/auth/login',body={'login':'guest','password':PASSWORD}).json()['access_token']
    assert stand.request('POST','/auth/logout','guest').status_code==200
    assert stand.request('POST','/auth/logout','guest').status_code==200
    assert stand.request('GET','/me','guest').status_code==401
    assert stand.request('GET','/hotels','guest').status_code==401
    assert stand.request('GET','/me',headers={'Authorization':'Bearer '+second}).status_code==200
    assert stand.request('POST','/auth/logout').status_code==401
    with db('access') as c:
        from hashlib import sha256
        assert c.execute('SELECT count(*) FROM sessions WHERE token_hash=%s',(sha256(first.encode()).hexdigest(),)).fetchone()[0]==0
    stand.request('POST','/auth/logout',headers={'Authorization':'Bearer '+second})


def test_block_unblock_requires_new_login(stand):
    body=registration()
    uid=stand.request('POST','/auth/register',body=body).json()['id']
    login=body['login'];stand.token(login)
    assert stand.request('POST',f'/users/{uid}/unblock','guest').status_code==403
    assert stand.request('POST',f'/users/{uid}/block','admin').status_code==200
    assert stand.request('GET','/me',login).status_code==401
    assert stand.request('POST','/auth/login',body={'login':login,'password':PASSWORD}).status_code==401
    assert stand.request('POST',f'/users/{uid}/unblock','admin').json()['is_active']
    assert stand.request('GET','/me',login).status_code==401
    stand.tokens.pop(login)
    assert stand.request('GET','/me',login).status_code==200


def test_assignment_read_and_profile_scope(stand):
    name='test-'+uuid4().hex[:12]
    uid=stand.request('POST','/users','admin',{'login':name,'display_name':'Сотрудник','password':PASSWORD,'role':'staff'}).json()['id']
    assert stand.request('PUT',f'/users/{uid}/hotels','admin',{'hotel_ids':[H2]}).status_code==200
    assert stand.request('GET',f'/users/{uid}/hotels','admin').json()['hotel_ids']==[H2]
    assert stand.request('GET','/me',name).json()['hotel_ids']==[H2]
    assert stand.request('GET',f'/users/{uid}/hotels',name).status_code==403
    assert stand.request('GET',f'/hotels/{H1}/bookings',name).status_code==403
    assert stand.request('GET',f'/hotels/{H2}/bookings',name).status_code==200


def test_body_limit_and_no_store(stand):
    assert stand.request('POST','/auth/register',body={**registration(),'display_name':'x'*65537}).status_code==413
    response=stand.request('GET','/me','guest')
    assert response.headers['cache-control']=='no-store'
    assert response.headers['x-content-type-options']=='nosniff'
    assert response.headers['x-request-id']
    for service in [BASE,os.environ['ACCESS_URL'],os.environ['PLACEMENT_URL']]:
        assert httpx.get(service+'/ready',trust_env=False).json()['status']=='ready'
