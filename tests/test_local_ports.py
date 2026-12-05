import importlib.util
from pathlib import Path
from dotenv import dotenv_values
import pytest

@pytest.fixture
def launcher(monkeypatch):
    for name in ['ACCESS_PORT','PLACEMENT_PORT','GATEWAY_PORT']:monkeypatch.delenv(name,raising=False)
    path=Path(__file__).resolve().parents[1]/'scripts/local.py'
    spec=importlib.util.spec_from_file_location('test_local_launcher',path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def test_saved_ports_are_restored(launcher):
    saved={'ACCESS_URL':'http://127.0.0.1:18081','PLACEMENT_URL':'http://127.0.0.1:18082','BASE_URL':'http://127.0.0.1:18080'}
    assert launcher.configured_http_ports(saved)=={'access':18081,'placement':18082,'gateway':18080}

def test_overrides_update_urls_without_changing_credentials(launcher,monkeypatch,tmp_path):
    path=tmp_path/'lab.env'
    path.write_text('SERVICE_KEY=existing-test-secret\nACCESS_DATABASE_URL=existing-database\nACCESS_URL=http://127.0.0.1:8001\nPLACEMENT_URL=http://127.0.0.1:8002\nBASE_URL=http://127.0.0.1:8000\n',encoding='utf-8')
    for key,value in [('ACCESS_PORT','18081'),('PLACEMENT_PORT','18082'),('GATEWAY_PORT','18080')]:monkeypatch.setenv(key,value)
    ports=launcher.configured_http_ports(dotenv_values(path))
    launcher.save_http_ports(path,ports)
    saved=dotenv_values(path)
    assert saved['SERVICE_KEY']=='existing-test-secret'
    assert saved['ACCESS_DATABASE_URL']=='existing-database'
    assert [saved[k] for k in ['ACCESS_URL','PLACEMENT_URL','BASE_URL']]==['http://127.0.0.1:18081','http://127.0.0.1:18082','http://127.0.0.1:18080']


def test_stale_inaccessible_pid_is_not_terminated(launcher,monkeypatch,tmp_path):
    import json
    import sys
    import types
    import psutil
    class UnrelatedProcess:
        def cwd(self):raise psutil.AccessDenied(pid=123)
        def terminate(self):raise AssertionError('An unverified process was terminated')
    fake=types.SimpleNamespace(Process=lambda pid:UnrelatedProcess(),NoSuchProcess=psutil.NoSuchProcess,AccessDenied=psutil.AccessDenied)
    monkeypatch.setitem(sys.modules,'psutil',fake)
    monkeypatch.setattr(launcher,'WORK',tmp_path)
    (tmp_path/'processes.json').write_text(json.dumps({'access':123}))
    launcher.stop(['access'])
    assert json.loads((tmp_path/'processes.json').read_text())=={}
