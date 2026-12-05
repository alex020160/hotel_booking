import os
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from dotenv import dotenv_values
state=Path(os.environ.get('HOTEL_LOCAL_DIR', str(ROOT/'.local')))/'lab.env'
if not state.exists():raise SystemExit('Run scripts/local.py start first')
os.environ.update({k:v for k,v in dotenv_values(state).items() if v is not None})
os.environ['PYTHONPATH']=str(ROOT)
action=sys.argv[1] if len(sys.argv)>1 else 'test'
if action=='test':
    if os.getenv('RUN_INTEGRATION_TESTS') != '1':
        raise SystemExit('Set RUN_INTEGRATION_TESTS=1 explicitly; use a dedicated seeded test stand')
    os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD']='1'
    raise SystemExit(subprocess.call([sys.executable,'-m','pytest','--junitxml=test-results/integration.xml'],cwd=ROOT))
elif action=='load-fixture':
    from scripts.seed import seed_access,seed_placement
    seed_access(load=True);seed_placement(load=True)
elif action=='load':
    subprocess.run([sys.executable,'scripts/load_test.py'],cwd=ROOT,check=True)
else:raise SystemExit('Use test, load-fixture or load')
