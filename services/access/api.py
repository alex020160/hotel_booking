from typing import Annotated
from uuid import UUID
from fastapi import Depends, Request, Query, Response
from common.schemas import Login, NewUser, RegisterGuest, ChangeRole, Assignments, Introspect
from common.database import ready
from common.web import make_app, bearer, role, service_only
from services.access import application as a

app = make_app('access')

@app.get('/ready')
def readiness():
    return ready(a.factory, 'access')

def actor(request: Request):
    return a.context_for(bearer(request))

def admin(context=Depends(actor)):
    role(context, 'admin')
    return context

@app.post('/api/v1/auth/login')
def login(data: Login, response: Response):
    result, current_role = a.login(data)
    response.headers['X-User-Role'] = current_role
    return result

@app.post('/api/v1/auth/register', status_code=201)
def register(data: RegisterGuest):
    return a.register_guest(data)

@app.post('/api/v1/auth/logout')
def logout(request: Request):
    return a.logout(bearer(request))

@app.get('/api/v1/me')
def profile(request: Request):
    return a.profile(bearer(request))

@app.get('/api/v1/users')
def users(limit: Annotated[int, Query(ge=1,le=100)]=20, offset: Annotated[int, Query(ge=0)]=0, context=Depends(admin)):
    return a.users(limit, offset)

@app.post('/api/v1/users', status_code=201)
def create_user(data: NewUser, context=Depends(admin)):
    return a.create_user(data)

@app.patch('/api/v1/users/{user_id}/role')
def change_role(user_id: UUID, data: ChangeRole, context=Depends(admin)):
    return a.change_user(user_id, new_role=data.role.value)

@app.put('/api/v1/users/{user_id}/hotels')
def assign_hotels(user_id: UUID, data: Assignments, context=Depends(admin)):
    return a.assign_hotels(user_id, data.hotel_ids)

@app.get('/api/v1/users/{user_id}/hotels')
def assigned_hotels(user_id: UUID, context=Depends(admin)):
    return a.assigned_hotels(user_id)

@app.post('/api/v1/users/{user_id}/block')
def block_user(user_id: UUID, context=Depends(admin)):
    return a.change_user(user_id, block=True)

@app.post('/api/v1/users/{user_id}/unblock')
def unblock_user(user_id: UUID, context=Depends(admin)):
    return a.change_user(user_id, unblock=True)

@app.get('/api/v1/guests')
def guest(login: Annotated[str, Query(min_length=1,max_length=80)], context=Depends(actor)):
    role(context, 'staff', 'admin')
    return a.find_guest(login)

@app.post('/internal/v1/introspect', dependencies=[Depends(service_only)])
def introspect(data: Introspect):
    return a.context_for(data.token)

@app.get('/internal/v1/users/{user_id}', dependencies=[Depends(service_only)])
def internal_user(user_id: UUID):
    return a.get_internal_user(user_id)
