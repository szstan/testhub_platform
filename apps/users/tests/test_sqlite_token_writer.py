"""File-backed SQLite reproducer; shared-cache memory DBs use different locks."""
from pathlib import Path
import json
import os
import subprocess
import sys

import pytest


def _trial(tmp_path, legacy, mode):
    root = Path(__file__).resolve().parents[3]
    code = r'''
import sys,os,json,threading
from contextlib import contextmanager
from pathlib import Path
sys.path.insert(0,sys.argv[1]);sys.argv=['manage.py','migrate']
import decouple
os.environ.update(DJANGO_SETTINGS_MODULE='backend.test_settings',APP_ENV='testing',DEBUG='true')
decouple.config=decouple.Config(decouple.RepositoryEmpty())
import backend.test_settings as cfg
cfg.DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':os.environ['TRIAL_DB'],'OPTIONS':{'timeout':3}}}
cfg.LOGGING={'version':1,'disable_existing_loggers':False,'handlers':{'console':{'class':'logging.StreamHandler'}},'root':{'handlers':['console'],'level':'ERROR'}}
cfg.MEDIA_ROOT=Path(os.environ['TRIAL_DB']).parent/'media'
import django;django.setup()
from django.core.management import call_command
from django.db import connections,transaction
from apps.users.models import User
from apps.users.token_issuance import locked_active_user
from apps.assistant.models import AssistantSession,ChatMessage
from apps.assistant.delivery import acquire_delivery,finalize_delivery
call_command('migrate',run_syncdb=True,verbosity=0,interactive=False,skip_checks=True)
user=User.objects.create_user(username='refresh-owner');other=User.objects.create_user(username='other-writer')
session=AssistantSession.objects.create(user=user,session_id='one')
delivery=acquire_delivery(session,'prompt')
@contextmanager
def old(user_id):
 with transaction.atomic():yield User.objects.select_for_update().get(pk=user_id)
legacy=os.environ['LEGACY']=='1';mode=os.environ['MODE']
lock=old if legacy else locked_active_user
ready=threading.Event();release=threading.Event();entered=threading.Event();finished=threading.Event();errors=[]
def writer():
 try:
  with transaction.atomic():
   User.objects.filter(pk=other.pk).update(first_name='writing');ready.set();assert release.wait(5)
 finally:connections.close_all()
def issuer():
 try:
  entered.set()
  if mode=='refresh':
   with lock(user.pk):User.objects.filter(pk=user.pk).update(first_name='issued')
  elif legacy:
   with transaction.atomic():
    current=AssistantSession.objects.select_for_update().get(pk=session.pk)
    ChatMessage.objects.create(session=current,role='assistant',content='reply')
  else:finalize_delivery(delivery,{'answer':'reply','conversation_id':'owned','message_id':'fixture'})
 except Exception as e:errors.append(type(e).__name__)
 finally:finished.set();connections.close_all()
a=threading.Thread(target=writer);a.start();assert ready.wait(5)
b=threading.Thread(target=issuer);b.start();assert entered.wait(5)
try:finished.wait(.4)
finally:release.set()
a.join(5);b.join(5);assert not a.is_alive() and not b.is_alive()
value=User.objects.get(pk=user.pk).first_name if mode=='refresh' else ('issued' if ChatMessage.objects.filter(role='assistant').exists() else '')
print('SQLITE_RESULT='+json.dumps({'errors':errors,'value':value}))
'''
    env = {k: v for k, v in os.environ.items() if k.upper() in {'PATH', 'SYSTEMROOT', 'WINDIR', 'PATHEXT', 'TEMP', 'TMP'}}
    env.update(TRIAL_DB=str(tmp_path / 'trial.sqlite3'), LEGACY='1' if legacy else '0', MODE=mode, LANG='C')
    result = subprocess.run([sys.executable, '-I', '-X', 'utf8', '-c', code, str(root)],
                            env=env, cwd=tmp_path, capture_output=True, timeout=40)
    assert result.returncode == 0, result.stderr.decode(errors='replace')[-1000:]
    line = next(s for s in result.stdout.decode('utf8').splitlines() if s.startswith('SQLITE_RESULT='))
    observed = json.loads(line.split('=', 1)[1])
    if legacy:
        assert observed['errors'] == ['OperationalError'] and observed['value'] == ''
    else:
        assert observed['errors'] == [] and observed['value'] == 'issued'


@pytest.mark.parametrize('legacy', [True, False])
def test_sqlite_writer_reservation_precedes_token_snapshot(tmp_path, legacy):
    _trial(tmp_path, legacy, 'refresh')


@pytest.mark.parametrize('legacy', [True, False])
def test_sqlite_writer_reservation_precedes_delivery_snapshot(tmp_path, legacy):
    _trial(tmp_path, legacy, 'delivery')
