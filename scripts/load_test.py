"""Ten closed-loop clients: two-minute warmup, five-minute measurement."""
import asyncio
import json
import math
import os
import platform
import statistics
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import httpx
import psutil

async def phase(base, tokens, hotels, seconds):
    start=time.perf_counter();finish=start+seconds;latencies=[];statuses={}
    async def user(number):
        local=datetime.now(ZoneInfo('Europe/Moscow')).date()
        iteration=0
        async with httpx.AsyncClient(base_url=base,headers={'Authorization':'Bearer '+tokens[number]},timeout=6,trust_env=False) as client:
            while time.perf_counter()<finish:
                day=1+(number+iteration)%60;nights=1+(number+iteration)%7
                params={'hotel_id':hotels[(number+iteration)%len(hotels)],'check_in':str(local+timedelta(days=day)),'check_out':str(local+timedelta(days=day+nights)),'guest_count':1+(iteration%2)}
                clock=time.perf_counter()
                try:
                    r=await client.get('/api/v1/availability',params=params)
                    status=r.status_code
                    if status==200:
                        payload=r.json()
                        if not isinstance(payload.get('items'),list) or not isinstance(payload.get('total'),int):
                            status='200_invalid'
                except httpx.HTTPError:status=0
                except (ValueError,AttributeError):status='200_invalid'
                latencies.append((time.perf_counter()-clock)*1000)
                statuses[str(status)]=statuses.get(str(status),0)+1
                iteration+=1
    await asyncio.gather(*(user(i) for i in range(10)))
    values=sorted(latencies)
    elapsed=time.perf_counter()-start
    return {'configured_seconds':seconds,'actual_seconds':round(elapsed,3),'requests':len(values),'requests_per_second':round(len(values)/elapsed,2),'statuses':statuses,'mean_ms':round(statistics.mean(values),2),'p50_ms':round(values[math.ceil(.5*len(values))-1],2),'p95_ms':round(values[math.ceil(.95*len(values))-1],2),'p99_ms':round(values[math.ceil(.99*len(values))-1],2),'max_ms':round(max(values),2),'unexpected_error_percent':round(100*(len(values)-statuses.get('200',0))/len(values),4)}

async def main():
    base=os.getenv('BASE_URL','http://127.0.0.1:8000')
    async with httpx.AsyncClient(base_url=base,trust_env=False) as c:
        version=(await c.get('/openapi.json')).json()['info']['version']
        expected=os.getenv('EXPECTED_APP_VERSION','1.1.0')
        if version!=expected:raise RuntimeError(f'Expected application {expected}, received {version}')
        tokens=[]
        for i in range(10):
            result=await c.post('/api/v1/auth/login',json={'login':f'load{i:04}','password':os.environ['DEMO_PASSWORD']})
            result.raise_for_status();tokens.append(result.json()['access_token'])
        hotels=[h['id'] for h in (await c.get('/api/v1/hotels',headers={'Authorization':'Bearer '+tokens[0]})).json()['items']]
    report={'version':version,'date':datetime.now(ZoneInfo('Europe/Moscow')).isoformat(),'python':platform.python_version(),'os':platform.platform(),'logical_cpus':psutil.cpu_count(),'ram_gib':round(psutil.virtual_memory().total/1024**3,2),'host_fields_describe':'load generator; server resources recorded separately','concurrent_users':10,'distinct_accounts':10,'mode':'closed loop, no think time; all requests through Gateway'}
    report['warmup']=await phase(base,tokens,hotels,int(os.getenv('WARMUP_SECONDS','120')))
    report['measurement']=await phase(base,tokens,hotels,int(os.getenv('MEASURE_SECONDS','300')))
    report['criteria_met_on_this_host']=report['measurement']['p95_ms']<=700 and report['measurement']['unexpected_error_percent']<1
    target=Path(os.getenv('PERF_RESULT','test-results/load.json'));target.parent.mkdir(exist_ok=True,parents=True)
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))

if __name__=='__main__':asyncio.run(main())
