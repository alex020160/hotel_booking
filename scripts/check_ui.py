import json
import os
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dotenv import dotenv_values
if os.getenv('RUN_INTEGRATION_TESTS') != '1':
    raise SystemExit('Set RUN_INTEGRATION_TESTS=1 and select a dedicated test stand')
state=Path(os.environ.get('HOTEL_LOCAL_DIR', str(ROOT/'.local')))/'lab.env'
if not state.exists():
    raise SystemExit('Run scripts/local.py start for the selected test stand first')
os.environ.update({k:v for k,v in dotenv_values(state).items() if v is not None})
import httpx
import psycopg
from playwright.sync_api import sync_playwright

base=os.environ['BASE_URL']; password=os.environ['DEMO_PASSWORD']
screens=ROOT/'docs/screens';screens.mkdir(parents=True,exist_ok=True)
username='test-ui-'+uuid4().hex[:8];uid=None;bookings=[];errors=[];flows=[]


def db(service):
    return psycopg.connect(os.environ[service.upper()+'_DATABASE_URL'].replace('postgresql+psycopg:','postgresql:'))


try:
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='chrome',headless=True)
        page=browser.new_page(viewport={'width':1366,'height':1000},device_scale_factor=1)
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.goto(base);page.locator('#auth-switch').click()
        page.locator('#register-form [name=display_name]').fill('Новый гость')
        page.locator('#register-form [name=login]').fill(username)
        page.locator('#register-form [name=password]').fill(password)
        page.locator('#register-form [name=password_repeat]').fill(password+'x')
        page.locator('#register-form button').click()
        page.wait_for_function("document.querySelector('#message').textContent.includes('не совпадают')")
        flows.append('password_confirmation')
        page.locator('#register-form [name=password_repeat]').fill(password)
        page.locator('#auth-switch').click();page.locator('#auth-switch').click()
        page.screenshot(path=str(screens/'registration-desktop.png'),full_page=True)
        page.set_viewport_size({'width':390,'height':844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.screenshot(path=str(screens/'registration-mobile.png'),full_page=True)
        page.set_viewport_size({'width':1366,'height':1000})
        with page.expect_response(lambda r:r.url.endswith('/auth/register') and r.request.method=='POST') as registered:
            page.locator('#register-form button').click()
        assert registered.value.status==201
        uid=registered.value.json()['id']
        page.wait_for_function("document.querySelector('#message').textContent.includes('Учётная запись создана')")
        assert uid and page.locator('#login-form [name=login]').input_value()==username
        flows.append('guest_registration')

        def login(name):
            page.locator('#login-form [name=login]').fill(name)
            page.locator('#login-form [name=password]').fill(password)
            page.locator('#login-form button').click()
            page.locator('#workspace').wait_for(state='visible')
            page.wait_for_function("!document.querySelector('#login-form').dataset.busy")

        login(username)
        assert page.locator('[data-tab=users]').is_hidden()
        assert 'Новый гость' in page.locator('#identity').inner_text()
        token=page.evaluate('state.token')
        page.locator('#search-form button').click()
        page.locator('#search-results table').wait_for()
        page.screenshot(path=str(screens/'search-current.png'),full_page=True)
        with page.expect_response(lambda r:r.url.endswith('/api/v1/bookings') and r.request.method=='POST') as booked:
            page.locator('#search-results button').filter(has_text='Забронировать').first.click()
        assert booked.value.status==201
        bookings.append(booked.value.json()['id'])
        page.wait_for_function("document.querySelector('#message').textContent.includes('Бронирование подтверждено')")
        page.locator('[data-tab=mine]').click()
        page.locator('#mine-results table').wait_for()
        page.locator('#mine-results button').filter(has_text='Карточка').first.click()
        page.locator('#card').wait_for(state='visible')
        page.locator('#card button').click()
        page.once('dialog',lambda dialog:dialog.accept())
        page.locator('#mine-results button').filter(has_text='Отменить').first.click()
        page.wait_for_function("document.querySelector('#mine-results').textContent.includes('Отменено')")
        flows.append('new_guest_booking_card_cancel')
        page.locator('#logout').click();page.locator('#login-panel').wait_for(state='visible')
        assert httpx.get(base+'/api/v1/me',headers={'Authorization':'Bearer '+token},trust_env=False).status_code==401
        flows.append('server_logout')
        login('staff')
        assert page.locator('#search-form [name=hotel_id] option').count()==1
        page.locator('[data-tab=journal]').click()
        page.locator('#journal-results').get_by_text('Записей не найдено.').wait_for()
        flows.append('staff_assigned_hotel_only')
        page.locator('#logout').click();page.locator('#login-panel').wait_for(state='visible')
        login('admin');page.locator('[data-tab=users]').click();page.locator('#users-results table').wait_for()
        row=page.locator('#users-results tr').filter(has=page.get_by_text('staff',exact=True))
        row.get_by_role('button',name='Отели',exact=True).click()
        page.locator('#assign').wait_for(state='visible')
        assert page.locator('#assign-options input:checked').count()==1
        assert 'Север' in page.locator('#assign-options label').filter(has=page.locator('input:checked')).inner_text()
        page.locator('#assign-close').click()
        flows.append('assignment_prefill')
        row=page.locator('#users-results tr').filter(has=page.get_by_text(username,exact=True))
        page.once('dialog',lambda dialog:dialog.accept());row.get_by_role('button',name='Блокировать',exact=True).click()
        row.get_by_role('button',name='Восстановить',exact=True).wait_for()
        page.once('dialog',lambda dialog:dialog.accept());row.get_by_role('button',name='Восстановить',exact=True).click()
        row.get_by_role('button',name='Блокировать',exact=True).wait_for()
        flows.append('admin_block_unblock')
        assert not errors,errors
        browser.close()
finally:
    with db('placement') as c:
        for bid in bookings:c.execute('DELETE FROM bookings WHERE id=%s',(bid,))
    with db('access') as c:
        if not uid:
            found=c.execute('SELECT id FROM users WHERE login=%s',(username,)).fetchone()
            uid=found[0] if found else None
        if uid:
            c.execute('DELETE FROM sessions WHERE user_id=%s',(uid,));c.execute('DELETE FROM users WHERE id=%s',(uid,))

result={'date':datetime.now(ZoneInfo('Europe/Moscow')).isoformat(),'browser':'Chrome headless','flows':flows,'page_errors':errors,'result':'passed','mobile_width':390}
(ROOT/'test-results/ui.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print('UI checks passed:',', '.join(flows))
