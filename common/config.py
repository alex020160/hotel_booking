import os
from dotenv import load_dotenv

load_dotenv()
ACCESS_URL = os.getenv('ACCESS_URL', 'http://127.0.0.1:8001')
PLACEMENT_URL = os.getenv('PLACEMENT_URL', 'http://127.0.0.1:8002')
SERVICE_KEY = os.environ.get('SERVICE_KEY', '')
if len(SERVICE_KEY) < 24:
    raise RuntimeError('Set SERVICE_KEY (at least 24 characters) in .env')

def db_url(service):
    return os.environ[f'{service.upper()}_DATABASE_URL']
