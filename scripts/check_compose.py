"""Checks an isolated Compose project; credentials stay in a private local directory."""
import argparse
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from dotenv import dotenv_values

ROOT=Path(__file__).resolve().parents[1]


class Stand:
    def __init__(self,args):
        self.args=args
        self.state=Path(args.state_dir).resolve()
        self.state.mkdir(parents=True,exist_ok=True)
        self.output=Path(args.output_dir).resolve()
        self.output.mkdir(parents=True,exist_ok=True)
        self.envfile=self.state/'.env'
        if not self.envfile.exists():
            pw={k:secrets.token_hex(20) for k in ['postgres','access','placement','service']}
            values={'POSTGRES_PASSWORD':pw['postgres'],'ACCESS_DB_PASSWORD':pw['access'],
                    'PLACEMENT_DB_PASSWORD':pw['placement'],'SERVICE_KEY':pw['service'],
                    'DEMO_PASSWORD':'StudyHotel_2026!',
                    'ACCESS_DATABASE_URL':f'postgresql+psycopg://access_app:{pw["access"]}@postgres:5432/access_db',
                    'PLACEMENT_DATABASE_URL':f'postgresql+psycopg://placement_app:{pw["placement"]}@postgres:5432/placement_db',
                    'TEST_HTTP_PORT':str(args.port)}
            self.envfile.write_text('\n'.join(k+'='+v for k,v in values.items())+'\n',encoding='utf-8')
        self.private=dict(dotenv_values(self.envfile))
        self.env={**os.environ,**self.private}
        self.base='http://127.0.0.1:'+self.private.get('TEST_HTTP_PORT',str(args.port))
        self.prefix=['docker','compose','--env-file',str(self.envfile),'-p',args.project,
                     '-f','compose.yaml','-f','compose.test.yaml']

    def redact(self,value):
        for key in ['POSTGRES_PASSWORD','ACCESS_DB_PASSWORD','PLACEMENT_DB_PASSWORD','SERVICE_KEY']:
            value=value.replace(self.private[key],'<redacted>')
        return value

    def run(self,cmd,env=None):
        result=subprocess.run(cmd,cwd=ROOT,env=env or self.env,capture_output=True,text=True,encoding='utf-8',errors='replace')
        output=self.redact(result.stdout+'\n'+result.stderr).strip()
        if result.returncode:
            raise RuntimeError(f'Command failed ({result.returncode}): '+output[-5000:])
        return result.stdout.strip()

    def compose(self,*args,env=None):return self.run(self.prefix+list(args),env)

    def save(self,name,value):
        (self.output/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

    def start(self):
        self.compose('config','--quiet')
        self.compose('up','--build','-d','--wait','--wait-timeout','180')
        self.snapshot()
        print('Compose ready at '+self.base,flush=True)

    def snapshot(self):
        info=json.loads(self.run(['docker','info','--format','{{json .}}']))
        server={k:info[k] for k in ['ServerVersion','OSType','Architecture','NCPU','MemTotal','KernelVersion']}
        containers={}
        for service in ['postgres','access','placement','gateway']:
            cid=self.compose('ps','-q',service)
            item=json.loads(self.run(['docker','inspect',cid]))[0]
            containers[service]={'id':cid,'image':item['Image'],'health':item['State'].get('Health',{}).get('Status'),
                'memory_limit_bytes':item['HostConfig']['Memory'],'cpuset':item['HostConfig']['CpusetCpus'],
                'published_ports':item['NetworkSettings']['Ports'],'oom_killed':item['State']['OOMKilled']}
        runtime=json.loads(self.compose('exec','-T','gateway','python','-c',
            'import json,platform,fastapi,sqlalchemy,alembic;print(json.dumps({"python":platform.python_version(),"fastapi":fastapi.__version__,"sqlalchemy":sqlalchemy.__version__,"alembic":alembic.__version__}))'))
        pg=self.compose('exec','-T','postgres','psql','-U','postgres','-Atc','SHOW server_version')
        runtime['postgresql']=pg
        version=httpx.get(self.base+'/openapi.json',trust_env=False).json()['info']['version']
        assert version=='1.1.0'
        result={'version':version,'date':datetime.now(ZoneInfo('Europe/Moscow')).isoformat(),
                'compose':self.run(['docker','compose','version','--short']),
                'docker_desktop':self.run(['docker','version','--format','{{.Server.Platform.Name}}']),
                'engine':server,'runtime':runtime,'containers':containers,
                'application_memory_limit_bytes':sum(c['memory_limit_bytes'] for c in containers.values()),
                'gateway_url':self.base,'other_running_containers':self.run(['docker','ps','--format','{{.Names}}']).splitlines()}
        self.save('environment.json',result)
        return result

    def test(self):
        env={**self.env,'TEST_AUTH_REQUESTS_PER_MINUTE':'1000','TEST_AUTH_TOTAL_PER_MINUTE':'2000'}
        self.compose('up','-d','--no-deps','--wait','gateway',env=env)
        runner="""import subprocess,sys,os
p=subprocess.run([sys.executable,'-m','pip','install','--user','-r','requirements-dev.txt'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
if p.returncode: print(p.stdout);sys.exit(p.returncode)
os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD']='1'
sys.exit(subprocess.call([sys.executable,'-m','pytest','--junitxml=test-results/integration.xml']))
"""
        try:
            args=['run','--rm','--no-deps','-T','--entrypoint','python',
                  '-v',str(self.output)+':/app/test-results','-e','RUN_INTEGRATION_TESTS=1',
                  '-e','BASE_URL=http://gateway:8000','-e','ACCESS_DATABASE_URL','-e','PLACEMENT_DATABASE_URL','-e','DEMO_PASSWORD',
                  'gateway','-c',runner]
            output=self.compose(*args)
            (self.state/'integration-output.txt').write_text(self.redact(output),encoding='utf-8')
            import xml.etree.ElementTree as ET
            root=ET.parse(self.output/'integration.xml');suite=root.getroot().find('testsuite')
            assert suite is not None
            result={k:int(suite.get(k,'0')) for k in ['tests','failures','errors','skipped']}
            result['seconds']=float(suite.get('time'))
            assert result['tests']==47 and not any(result[k] for k in ['failures','errors','skipped']),result
            for element in root.iter('testsuite'):element.attrib.pop('hostname',None)
            root.write(self.output/'integration.xml',encoding='utf-8',xml_declaration=True)
            result['covered_operations']=len(json.loads((self.output/'route-coverage.json').read_text()))
            self.save('tests.json',result)
            print('Container tests: '+json.dumps(result),flush=True)
        finally:
            self.compose('up','-d','--no-deps','--wait','gateway')

    def counts(self):
        result={}
        for database,tables in [('access_db',['users']),('placement_db',['hotels','rooms','bookings'])]:
            for table in tables:
                result[table]=int(self.compose('exec','-T','postgres','psql','-U','postgres','-d',database,'-Atc','SELECT count(*) FROM '+table))
        return result

    def fixture(self):
        self.compose('exec','-T','access','python','-m','scripts.seed','access','--load')
        self.compose('exec','-T','placement','python','-m','scripts.seed','placement','--load')
        result=self.counts()
        assert result=={'users':1000,'hotels':2,'rooms':100,'bookings':10000},result
        self.save('fixture.json',result)
        print('Load fixture: '+json.dumps(result),flush=True)

    def persistence(self):
        with httpx.Client(base_url=self.base,timeout=10,trust_env=False) as client:
            token=client.post('/api/v1/auth/login',json={'login':'guest','password':self.private['DEMO_PASSWORD']}).json()['access_token']
            client.headers['Authorization']='Bearer '+token
            hotel=client.get('/api/v1/hotels').json()['items'][0]['id']
            room=client.get('/api/v1/hotels/'+hotel+'/rooms').json()['items'][0]['id']
            day=datetime.now(ZoneInfo('Europe/Moscow')).date()+timedelta(days=91)
            payload={'room_id':room,'check_in':str(day),'check_out':str(day+timedelta(days=2)),'guest_count':1}
            response=client.post('/api/v1/bookings',json=payload,headers={'Idempotency-Key':str(uuid4())})
            assert response.status_code==201,response.text
            booking=response.json()
            before=json.loads(self.compose('exec','-T','postgres','psql','-U','postgres','-d','placement_db','-Atc',
                "SELECT row_to_json(b) FROM bookings b WHERE id='"+booking['id']+"'"))
        ids_before={s:self.compose('ps','-q',s) for s in ['postgres','access','placement','gateway']}
        self.compose('down')
        self.compose('up','-d','--wait','--wait-timeout','180')
        with httpx.Client(base_url=self.base,headers={'Authorization':'Bearer '+token},timeout=10,trust_env=False) as client:
            response=client.get('/api/v1/bookings/'+booking['id'])
            assert response.status_code==200 and response.json()==booking,response.text
            assert client.get('/').status_code==200
        after=json.loads(self.compose('exec','-T','postgres','psql','-U','postgres','-d','placement_db','-Atc',
            "SELECT row_to_json(b) FROM bookings b WHERE id='"+booking['id']+"'"))
        assert before==after
        ids_after={s:self.compose('ps','-q',s) for s in ids_before}
        assert all(ids_before[s]!=ids_after[s] for s in ids_before)
        self.compose('exec','-T','postgres','psql','-U','postgres','-d','placement_db','-Atc',"DELETE FROM bookings WHERE id='"+booking['id']+"'")
        result={'all_four_containers_recreated':True,'same_volume':True,'booking_api_unchanged':True,
                'full_booking_row_unchanged':True,'existing_session_valid':True,'web_page_status':200,'probe_booking_removed':True}
        self.save('persistence.json',result)
        print('Persistence: '+json.dumps(result),flush=True)

    def load(self):
        self.fixture()
        before=self.snapshot()
        command=[sys.executable,'scripts/load_test.py']
        env={**self.env,'BASE_URL':self.base,'WARMUP_SECONDS':str(self.args.warmup_seconds),
             'MEASURE_SECONDS':str(self.args.measure_seconds),'PERF_RESULT':str(self.output/'load.json')}
        process=subprocess.Popen(command,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8')
        samples=[]
        sampling_started=time.perf_counter()
        names=[self.compose('ps','-q',s) for s in ['postgres','access','placement','gateway']]
        while process.poll() is None:
            raw=self.run(['docker','stats','--no-stream','--format','{{json .}}',*names])
            samples.append({'elapsed_seconds':round(time.perf_counter()-sampling_started,3),'containers':[json.loads(line) for line in raw.splitlines() if line]})
            try:process.wait(timeout=20)
            except subprocess.TimeoutExpired:pass
        output=process.communicate()[0]
        if process.returncode:raise RuntimeError(self.redact(output[-4000:]))
        report=json.loads((self.output/'load.json').read_text(encoding='utf-8'))
        report['deployment']='Docker Compose'
        report['server']={'engine_logical_cpus':before['engine']['NCPU'],'engine_memory_bytes':before['engine']['MemTotal'],
                          'application_memory_limit_bytes':before['application_memory_limit_bytes'],
                          'cpuset':'0-3 shared by all four application containers',
                          'background_containers':[n for n in before['other_running_containers'] if not n.startswith(self.args.project+'-')]}
        report['dataset']=self.counts()
        after=self.snapshot()
        report['all_containers_healthy_after']=all(c['health']=='healthy' and not c['oom_killed'] for c in after['containers'].values())
        logs=self.compose('logs','--no-color','--no-log-prefix')
        report['logs_contain_service_secrets']=any(self.private[k] in logs for k in ['POSTGRES_PASSWORD','ACCESS_DB_PASSWORD','PLACEMENT_DB_PASSWORD','SERVICE_KEY'])
        assert not report['logs_contain_service_secrets']
        self.save('load.json',report)
        self.save('resource-samples.json',samples)
        print('Load measurement: '+json.dumps(report['measurement']),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['start','test','fixture','persistence','load','stop','all','status'])
    parser.add_argument('--state-dir',default=str(ROOT/'.local-compose-tests'))
    parser.add_argument('--output-dir',default=str(ROOT/'test-results/container'))
    parser.add_argument('--project',default='hotel-booking-tests')
    parser.add_argument('--port',type=int,default=18190)
    parser.add_argument('--warmup-seconds',type=int,default=120)
    parser.add_argument('--measure-seconds',type=int,default=300)
    args=parser.parse_args()
    if args.warmup_seconds<1 or args.measure_seconds<1:parser.error('Durations must be positive')
    stand=Stand(args)
    if args.action=='all':
        try:stand.start();stand.test();stand.persistence();stand.load()
        finally:stand.compose('down')
    elif args.action=='stop':stand.compose('down')
    elif args.action=='status':print(json.dumps(stand.snapshot(),ensure_ascii=False))
    else:getattr(stand,args.action)()


if __name__=='__main__':main()
