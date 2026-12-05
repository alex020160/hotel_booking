"""Private local test stand; does not connect to installed PostgreSQL services."""
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit
from dotenv import dotenv_values, set_key

ROOT=Path(__file__).resolve().parents[1]
WORK=Path(os.environ.get('HOTEL_LOCAL_DIR', str(ROOT/'.local'))).resolve()
WORK.mkdir(exist_ok=True)
PROJECT=ROOT
BIN=Path(os.environ.get('PG_BIN',r'C:\Program Files\PostgreSQL\18\bin'))
PYTHON=Path(sys.executable)
ENVFILE=WORK/'lab.env'
SAVED=dotenv_values(ENVFILE) if ENVFILE.exists() else {}
SAVED_PG_PORT=urlsplit(SAVED.get('ACCESS_DATABASE_URL','')).port
PGPORT=int(os.environ.get('PG_PORT') or SAVED_PG_PORT or 55441)
if SAVED_PG_PORT and PGPORT != SAVED_PG_PORT:
    raise ValueError('PG_PORT differs from the saved database URL; use the saved port or a new HOTEL_LOCAL_DIR')

def configured_http_ports(saved):
    keys={'access':('ACCESS_PORT','ACCESS_URL',8001),'placement':('PLACEMENT_PORT','PLACEMENT_URL',8002),'gateway':('GATEWAY_PORT','BASE_URL',8000)}
    result={}
    for service,(override,url_key,default) in keys.items():
        value=int(os.environ.get(override) or (urlsplit(saved.get(url_key,'')).port or default))
        if not 1<=value<=65535:raise ValueError(f'{override} must be between 1 and 65535')
        result[service]=value
    if len(set(result.values()))!=len(result):raise ValueError('Service ports must be different')
    return result

def save_http_ports(path, ports):
    saved=dotenv_values(path)
    for service,url_key in [('access','ACCESS_URL'),('placement','PLACEMENT_URL'),('gateway','BASE_URL')]:
        value=f'http://127.0.0.1:{ports[service]}'
        if saved.get(url_key)!=value:set_key(str(path),url_key,value,quote_mode='never')

def check_bind_port(service, port):
    try:
        with socket.socket() as connection:
            connection.bind(('127.0.0.1',port))
            connection.listen(1)
    except OSError as exc:
        raise RuntimeError(f'Cannot open 127.0.0.1:{port} for {service} ({exc}). Set {service.upper()}_PORT to an available port and retry start; existing databases are preserved.') from None

PORTS=configured_http_ports(SAVED)

def environment():
    from dotenv import dotenv_values
    return {**os.environ,**dotenv_values(ENVFILE),'PYTHONPATH':str(PROJECT),'PYTHONIOENCODING':'utf-8'}

def setup():
    WORK.mkdir(exist_ok=True)
    if not ENVFILE.exists():
        passwords={k:secrets.token_hex(20) for k in ['postgres','access','placement','service']}
        env={'LAB_POSTGRES_PASSWORD':passwords['postgres'],'ACCESS_DATABASE_URL':f'postgresql+psycopg://access_app:{passwords["access"]}@127.0.0.1:{PGPORT}/access_db','PLACEMENT_DATABASE_URL':f'postgresql+psycopg://placement_app:{passwords["placement"]}@127.0.0.1:{PGPORT}/placement_db','ACCESS_URL':f'http://127.0.0.1:{PORTS["access"]}','PLACEMENT_URL':f'http://127.0.0.1:{PORTS["placement"]}','SERVICE_KEY':passwords['service'],'DEMO_PASSWORD':'StudyHotel_2026!','BASE_URL':f'http://127.0.0.1:{PORTS["gateway"]}','LAB_ACCESS_PASSWORD':passwords['access'],'LAB_PLACEMENT_PASSWORD':passwords['placement']}
        ENVFILE.write_text('\n'.join(k+'='+v for k,v in env.items())+'\n',encoding='utf-8')
    save_http_ports(ENVFILE,PORTS)
    env=environment()
    data=WORK/'pgdata'
    if not (data/'PG_VERSION').exists():
        passwordfile=WORK/'pg-password.txt'
        passwordfile.write_text(env['LAB_POSTGRES_PASSWORD'],encoding='utf-8')
        try:
            subprocess.run([str(BIN/'initdb.exe'),'-D',str(data),'-U','postgres','--auth-host=scram-sha-256','--auth-local=trust','--pwfile',str(passwordfile),'--encoding=UTF8','--locale=C'],check=True,stdout=subprocess.DEVNULL)
        finally:
            passwordfile.unlink(missing_ok=True)
    ready=subprocess.run([str(BIN/'pg_isready.exe'),'-h','127.0.0.1','-p',str(PGPORT)],capture_output=True).returncode==0
    if not ready:
        subprocess.run([str(BIN/'pg_ctl.exe'),'-D',str(data),'-l',str(WORK/'postgres.log'),'-o',f'-h 127.0.0.1 -p {PGPORT} -c max_connections=30','-w','start'],check=True,stdout=subprocess.DEVNULL)
    import psycopg
    from psycopg import sql
    with psycopg.connect(host='127.0.0.1',port=PGPORT,user='postgres',password=env['LAB_POSTGRES_PASSWORD'],dbname='postgres',autocommit=True) as c:
        c.execute('SET client_encoding TO SQL_ASCII')
        raw=c.execute('SHOW data_directory').fetchone()[0]
        if isinstance(raw,bytes):
            try:directory=raw.decode('utf-8')
            except UnicodeDecodeError:directory=raw.decode('mbcs')
        else:directory=raw
        c.execute('SET client_encoding TO UTF8')
        actual=Path(directory).resolve()
        if actual != data.resolve():raise RuntimeError('Port belongs to a different PostgreSQL cluster')
        for service in ['access','placement']:
            role=service+'_app';database=service+'_db'
            if not c.execute('SELECT 1 FROM pg_roles WHERE rolname=%s',(role,)).fetchone():c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {}').format(sql.Identifier(role),sql.Literal(env['LAB_'+service.upper()+'_PASSWORD'])))
            if not c.execute('SELECT 1 FROM pg_database WHERE datname=%s',(database,)).fetchone():c.execute(sql.SQL('CREATE DATABASE {} OWNER {}').format(sql.Identifier(database),sql.Identifier(role)))
            c.execute(sql.SQL('REVOKE CONNECT ON DATABASE {} FROM PUBLIC').format(sql.Identifier(database)))
            c.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(sql.Identifier(database),sql.Identifier(role)))
    print('Private PostgreSQL initialized on port',PGPORT)

def start(services=None):
    import httpx
    import psutil
    running=json.loads((WORK/'processes.json').read_text()) if (WORK/'processes.json').exists() else {}
    for service in services or ['access','placement','gateway']:
        url=f'http://127.0.0.1:{PORTS[service]}/ready'
        try:
            ready=httpx.get(url,timeout=.3)
            if ready.status_code==200:
                pid=running.get(service)
                try:
                    owned=pid and psutil.pid_exists(pid) and Path(psutil.Process(pid).cwd()).resolve()==PROJECT.resolve()
                except (psutil.NoSuchProcess,psutil.AccessDenied):
                    owned=False
                if owned and ready.json().get('service')==service:continue
                raise RuntimeError(f'Port {PORTS[service]} is already used; no process was stopped')
        except httpx.HTTPError:pass
        check_bind_port(service,PORTS[service])
        env={**environment(),'PORT':str(PORTS[service])}
        with (WORK/f'{service}.log').open('ab') as log:
            process=subprocess.Popen([str(PYTHON),'scripts/start_service.py',service],cwd=PROJECT,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
        running[service]=process.pid
        (WORK/'processes.json').write_text(json.dumps(running))
        for attempt in range(100):
            if process.poll() is not None:raise RuntimeError(f'{service} stopped; inspect {WORK / (service+".log")}')
            try:
                if httpx.get(url,timeout=.2).status_code==200:break
            except httpx.HTTPError:pass
            time.sleep(.2)
        else:raise RuntimeError(f'{service} did not become ready')
    print('Local services ready:',','.join(services or PORTS))
    print(f'Open http://127.0.0.1:{PORTS["gateway"]}')

def stop(services=None):
    import psutil
    path=WORK/'processes.json'
    running=json.loads(path.read_text()) if path.exists() else {}
    for service in services or list(running):
        pid=running.pop(service,None)
        if pid:
            try:
                p=psutil.Process(pid)
                if Path(p.cwd()).resolve()==PROJECT.resolve() and 'scripts/start_service.py' in ' '.join(p.cmdline()) and service in p.cmdline():
                    for child in p.children(recursive=True):child.terminate()
                    p.terminate()
                    p.wait(timeout=10)
            except psutil.NoSuchProcess:pass
            except psutil.AccessDenied:
                print(f'Skipped inaccessible recorded PID {pid}; ownership could not be verified')
    path.write_text(json.dumps(running))
    print('Selected test services stopped')

if __name__=='__main__':
    action=sys.argv[1]
    if action=='setup':setup()
    elif action=='start':
        setup()
        start(sys.argv[2:] or None)
    elif action=='stop':
        stop(sys.argv[2:] or None)
        if not sys.argv[2:] and (WORK/'pgdata/postmaster.pid').exists():
            subprocess.run([str(BIN/'pg_ctl.exe'),'-D',str(WORK/'pgdata'),'-m','fast','-w','stop'],check=True,stdout=subprocess.DEVNULL)
