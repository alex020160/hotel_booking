import os
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from alembic import command
from alembic.config import Config
from scripts.seed import seed_access, seed_placement

service=sys.argv[1]
if service in ['access','placement']:
    cfg=Config()
    cfg.set_main_option('script_location',str(Path(__file__).resolve().parent.parent/'migrations'/service))
    command.upgrade(cfg,'head')
    (seed_access if service=='access' else seed_placement)()
module='gateway.main:app' if service=='gateway' else f'services.{service}.api:app'
port=os.getenv('PORT','8000')
import uvicorn
uvicorn.run(module,host=os.getenv('HOST','127.0.0.1'),port=int(port),access_log=False,proxy_headers=False)
