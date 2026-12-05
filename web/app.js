'use strict';
const $ = s => document.querySelector(s);
const state = {token:null, role:null, hotels:[], rooms:new Map(), pending:null, busy:false, assignUser:null, hotelIds:[]};
const names = {guest:'Гость',staff:'Сотрудник',admin:'Администратор',confirmed:'Подтверждено',cancelled:'Отменено'};
const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
function message(text,error=false){$('#message').textContent=text;$('#message').className=error?'error':'';}
function action(label,fn,secondary=false){const b=el('button',label,secondary?'secondary':'');b.type='button';b.onclick=()=>safe(fn);return b;}
async function safe(fn){try{await fn();}catch(e){message(e.message,true);}}
async function api(path,method='GET',body=null,key=null){
  const headers={'Accept':'application/json'};if(state.token)headers.Authorization='Bearer '+state.token;if(body!==null)headers['Content-Type']='application/json';if(key)headers['Idempotency-Key']=key;
  let r;try{r=await fetch('/api/v1'+path,{method,headers,body:body===null?undefined:JSON.stringify(body)});}catch(e){throw Error('Соединение прервано. Повторите действие; ключ бронирования сохранён.');}
  const data=await r.json();if(!r.ok){if(r.status===401&&path!=='/auth/login')clearSession();throw Error(data.message+' (запрос '+data.request_id+')');}return {data,response:r};
}
function formValues(form){return Object.fromEntries([...new FormData(form)].filter(([k,v])=>v!==''));}
function authMode(register=false){
  $('#login-form').hidden=register;$('#register-form').hidden=!register;
  $('#auth-title').textContent=register?'Регистрация гостя':'Вход в систему';
  $('#auth-description').textContent=register?'Создайте учётную запись для бронирования номеров.':'Войдите в свою учётную запись или зарегистрируйтесь как гость.';
  $('#auth-switch').textContent=register?'Уже есть учётная запись? Войти':'Создать учётную запись гостя';
}
function clearSession(){
  state.token=null;state.pending=null;state.role=null;state.hotelIds=[];state.rooms.clear();state.hotels=[];
  $('#workspace').hidden=true;$('#login-panel').hidden=false;$('#logout').hidden=true;$('#identity').textContent='';
  for(const id of ['#card','#assign'])if($(id).open)$(id).close();
  for(const id of ['#search-results','#mine-results','#journal-results','#rooms-results','#users-results'])$(id).replaceChildren();
  authMode(false);
}
$('#logout').onclick=()=>safe(async()=>{
  // Keep the token available for a retry when the server cannot confirm revocation.
  await api('/auth/logout','POST');clearSession();message('Вы вышли из системы.');
});
$('#auth-switch').onclick=()=>{authMode($('#register-form').hidden);message('');};
async function all(path){const result=[];for(let offset=0;;offset+=100){const {data}=await api(path+(path.includes('?')?'&':'?')+'limit=100&offset='+offset);result.push(...data.items);if(result.length>=data.total)return result;}}
async function categories(form,allowAll){const {data}=await api('/hotels/'+form.elements.hotel_id.value+'/categories?limit=100');const select=form.elements.category_id;select.replaceChildren();if(allowAll){const o=el('option','Все категории');o.value='';select.append(o);}for(const c of data.items){const o=el('option',c.name+' · до '+c.capacity+' гостей');o.value=c.id;select.append(o);}}
function hotelName(id){return state.hotels.find(h=>h.id===id)?.name||'Отель';}
function roomName(id){return state.rooms.get(id)?.code||'Номер';}
function badge(status){return el('span',names[status], 'badge '+(status==='cancelled'?'cancelled':''));}
async function paged(target,path,columns,row,offset=0){
  const {data}=await api(path+(path.includes('?')?'&':'?')+'limit=20&offset='+offset);const box=$(target);box.replaceChildren();
  if(!data.total){box.append(el('p','Записей не найдено.'));return;}
  const scroll=el('div',undefined,'scroll'), table=el('table'),head=el('tr');for(const c of columns)head.append(el('th',c));table.append(head);
  for(const item of data.items){const tr=el('tr');for(const v of row(item)){const td=el('td');Array.isArray(v)?v.forEach(n=>td.append(n)):v instanceof Node?td.append(v):td.textContent=v;tr.append(td);}table.append(tr);}
  scroll.append(table);box.append(scroll);const nav=el('div',undefined,'pager');const back=action('Назад',()=>paged(target,path,columns,row,Math.max(0,offset-20)),true);back.disabled=offset===0;const next=action('Далее',()=>paged(target,path,columns,row,offset+20),true);next.disabled=offset+20>=data.total;nav.append(back,el('span',`${offset+1}–${Math.min(offset+20,data.total)} из ${data.total}`),next);box.append(nav);
}
async function card(id){const {data:b}=await api('/bookings/'+id);const content=$('#card-content');content.replaceChildren();for(const [k,v] of [['Отель',hotelName(b.hotel_id)],['Номер',roomName(b.room_id)],['Заезд',b.check_in],['Выезд',b.check_out],['Гостей',b.guest_count],['Состояние',names[b.status]],['Создано',new Date(b.created_at).toLocaleString('ru-RU')],['Номер брони',b.id]])content.append(el('dt',k),el('dd',String(v)));$('#card').showModal();}
function bookingRow(b){return [hotelName(b.hotel_id),roomName(b.room_id),b.check_in+' — '+b.check_out,b.guest_count,badge(b.status),[action('Карточка',()=>card(b.id),true),...(b.status==='confirmed'?[action('Отменить',async()=>{if(!confirm('Отменить бронирование?'))return;await api('/bookings/'+b.id+'/cancel','POST');message('Бронирование отменено.');await refreshCurrent();})]:[])]];}
const bookingColumns=['Отель','Номер','Период','Гостей','Состояние','Действия'];
async function mine(){await paged('#mine-results','/me/bookings',bookingColumns,bookingRow);}
async function journal(){if(!$('#journal-form').elements.hotel_id.value)throw Error('Нет назначенных отелей. Обратитесь к администратору.');const v=formValues($('#journal-form'));const hid=v.hotel_id;delete v.hotel_id;await paged('#journal-results','/hotels/'+hid+'/bookings?'+new URLSearchParams(v),bookingColumns,bookingRow);}
async function book(room){
  if(state.busy)return;state.busy=true;
  try{
    const form=$('#search-form'),v=formValues(form);const body={room_id:room.id,check_in:v.check_in,check_out:v.check_out,guest_count:Number(v.guest_count)};
    if(state.role!=='guest'){if(!v.recipient)throw Error('Введите логин получателя.');const {data}=await api('/guests?login='+encodeURIComponent(v.recipient));if(!data.items.length)throw Error('Активная учётная запись не найдена.');body.guest_id=data.items[0].id;}
    const fingerprint=JSON.stringify(body);if(!state.pending||state.pending.fingerprint!==fingerprint)state.pending={fingerprint,key:crypto.randomUUID()};
    const {data}=await api('/bookings','POST',body,state.pending.key);state.pending=null;message('Бронирование подтверждено: '+hotelName(data.hotel_id)+', номер '+room.code+', '+data.check_in+' — '+data.check_out+'.');await search();
  }finally{state.busy=false;}
}
async function search(){if(!$('#search-form').elements.hotel_id.value)throw Error('Нет назначенных отелей. Обратитесь к администратору.');const v=formValues($('#search-form'));delete v.recipient;v.guest_count=Number(v.guest_count);await paged('#search-results','/availability?'+new URLSearchParams(v),['Номер','Категория','Вместимость','Описание',''],r=>[r.code,r.category_name,r.capacity,r.description,action('Забронировать',()=>book(r))]);}
async function rooms(){const hid=$('#rooms-filter').elements.hotel_id.value;await paged('#rooms-results','/hotels/'+hid+'/rooms?include_inactive=true',['Номер','Категория','Описание','Состояние','Действия'],r=>[r.code,r.category_name,r.description,r.is_active?'Активен':'Отключён',[action('Описание',async()=>{const text=prompt('Новое описание номера',r.description);if(text===null)return;await api('/rooms/'+r.id,'PATCH',{description:text});await rooms();},true),action(r.is_active?'Отключить':'Включить',async()=>{await api('/rooms/'+r.id+'/availability','PATCH',{is_active:!r.is_active});await rooms();})]]);}
async function assignments(user){const {data}=await api('/users/'+user.id+'/hotels');state.assignUser=user.id;const box=$('#assign-options');box.replaceChildren();for(const h of state.hotels){const label=el('label'),input=el('input');input.type='checkbox';input.name='hotel_ids';input.value=h.id;input.checked=data.hotel_ids.includes(h.id);label.append(input,document.createTextNode(h.name));box.append(label);}$('#assign').showModal();}
async function users(){await paged('#users-results','/users',['Логин','Имя','Роль','Состояние','Действия'],u=>{const select=el('select');select.setAttribute('aria-label','Роль '+u.login);for(const r of ['guest','staff','admin']){const o=el('option',names[r]);o.value=r;o.selected=r===u.role;select.append(o);}return [u.login,u.display_name,names[u.role],u.is_active?'Активен':'Заблокирован',[select,action('Сохранить роль',async()=>{await api('/users/'+u.id+'/role','PATCH',{role:select.value});await users();}),...(u.role==='staff'?[action('Отели',()=>assignments(u),true)]:[]),action(u.is_active?'Блокировать':'Восстановить',async()=>{if(!confirm((u.is_active?'Заблокировать ':'Восстановить ')+u.login+'?'))return;await api('/users/'+u.id+(u.is_active?'/block':'/unblock'),'POST');await users();},true)]];});}
async function refreshCurrent(){const tab=document.querySelector('nav .selected').dataset.tab;if(tab==='mine')await mine();if(tab==='journal')await journal();}
for(const b of document.querySelectorAll('nav button'))b.onclick=()=>safe(async()=>{for(const t of document.querySelectorAll('.tab'))t.hidden=t.id!==b.dataset.tab;for(const n of document.querySelectorAll('nav button'))n.classList.toggle('selected',n===b);if(b.dataset.tab==='mine')await mine();if(b.dataset.tab==='journal')await journal();if(b.dataset.tab==='users')await users();if(b.dataset.tab==='rooms')await rooms();});
function submit(id,fn){
  $(id).onsubmit=e=>{e.preventDefault();const form=e.currentTarget,button=form.querySelector('button');
    if(form.dataset.busy)return;form.dataset.busy='1';button.disabled=true;
    safe(async()=>{try{await fn(form);}finally{delete form.dataset.busy;button.disabled=false;}});
  };
}
submit('#register-form',async form=>{
  const values=formValues(form);
  if(values.password!==values.password_repeat)throw Error('Пароли не совпадают.');
  delete values.password_repeat;
  const {data}=await api('/auth/register','POST',values);
  form.reset();authMode(false);$('#login-form').elements.login.value=data.login;
  $('#login-form').elements.password.focus();message('Учётная запись создана. Войдите с указанным паролем.');
});
submit('#login-form',async form=>{
  const {data}=await api('/auth/login','POST',formValues(form));state.token=data.access_token;form.elements.password.value='';
  try{
    const {data:user}=await api('/me');state.role=user.role;state.hotelIds=user.hotel_ids;
    $('#identity').textContent=user.display_name+' · '+names[state.role];state.hotels=await all('/hotels');
    for(const select of document.querySelectorAll('.hotels')){
      select.replaceChildren();
      const options=state.role==='staff'&&select.closest('#journal-form,#search-form')?state.hotels.filter(h=>state.hotelIds.includes(h.id)):state.hotels;
      for(const h of options){const o=el('option',h.name);o.value=h.id;select.append(o);}
    }
    state.rooms.clear();for(const h of state.hotels)for(const r of await all('/hotels/'+h.id+'/rooms'))state.rooms.set(r.id,r);
    for(const node of document.querySelectorAll('[data-roles]'))node.hidden=!node.dataset.roles.split(',').includes(state.role);
    $('#workspace').hidden=false;$('#login-panel').hidden=true;$('#logout').hidden=false;
    for(const t of document.querySelectorAll('.tab'))t.hidden=t.id!=='search';
    for(const n of document.querySelectorAll('nav button'))n.classList.toggle('selected',n.dataset.tab==='search');
    if($('#search-form').elements.hotel_id.value)await categories($('#search-form'),true);
    else $('#search-form').elements.category_id.replaceChildren();
    await categories($('#room-form'),false);
    message(state.role==='staff'&&!state.hotelIds.length?'Отели ещё не назначены. Обратитесь к администратору.':'Вход выполнен.');
  }catch(error){
    // Login may have succeeded before a catalogue dependency failed. Revoke that session.
    try{if(state.token)await api('/auth/logout','POST');}catch(_){}
    clearSession();throw error;
  }
});
submit('#search-form',search);submit('#journal-form',journal);submit('#rooms-filter',rooms);
submit('#room-form',async form=>{await api('/rooms','POST',formValues(form));message('Номер добавлен.');await rooms();});
submit('#user-form',async form=>{await api('/users','POST',formValues(form));form.elements.password.value='';message('Учётная запись создана.');await users();});
submit('#assign-form',async form=>{const ids=[...new FormData(form).getAll('hotel_ids')];await api('/users/'+state.assignUser+'/hotels','PUT',{hotel_ids:ids});$('#assign').close();message('Назначения сохранены.');});
$('#assign-close').onclick=()=>$('#assign').close();
$('#search-form').elements.hotel_id.onchange=()=>safe(()=>categories($('#search-form'),true));$('#room-form').elements.hotel_id.onchange=()=>safe(()=>categories($('#room-form'),false));
const start=new Date();start.setDate(start.getDate()+1);const end=new Date(start);end.setDate(end.getDate()+2);const local=d=>`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;$('#search-form').elements.check_in.value=local(start);$('#search-form').elements.check_out.value=local(end);
