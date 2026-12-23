"""Run the real application worker against an isolated local Docker Compose project."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import uuid
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('agent',Path(__file__).resolve().parents[1]/'recipes/ostree-rootfs/nulix-agent/nulix-agent.py')
agent=importlib.util.module_from_spec(spec);spec.loader.exec_module(agent)
identifier=str(uuid.uuid4())
environment={**os.environ,'COMPOSE_DISABLE_ENV_FILE':'1'}
compose={'services':{'app':{'image':'alpine:3.22','restart':'unless-stopped','command':['sh','-c','echo retained > /data/marker; exec sleep 600'],'volumes':['data:/data']}},'volumes':{'data':{}}}
with tempfile.TemporaryDirectory(prefix='nulix-app-docker-') as temporary:
    state=Path(temporary);directory=state/'applications'/identifier
    def owned_directory(path):
        Path(path).mkdir(mode=0o700,parents=True,exist_ok=True);return Path(path)
    def execute(action):
        command={'id':str(uuid.uuid4()),'applicationId':identifier,'action':action,'compose':compose,'expiresAt':(datetime.now(timezone.utc)+timedelta(minutes=20)).isoformat()}
        file=state/'command.json';file.write_text(json.dumps(command))
        # Test-only adaptation for the developer's non-root Docker Desktop session.
        with patch.object(agent.os,'geteuid',return_value=0),patch.object(agent,'private_dir',side_effect=owned_directory),patch.object(agent,'app_environment',return_value=environment):
            agent.apply_application_command(state,file)
        result=json.loads((state/'application-operation.json').read_text())
        assert result['status']=='succeeded',result
    try:
        execute('deploy')
        execute('stop')
        volume='nulix-'+identifier.replace('-','')+'_data'
        marker=subprocess.check_output(['docker','run','--rm','--volume',volume+':/data:ro','alpine:3.22','cat','/data/marker'],env=environment,text=True).strip()
        assert marker=='retained','stopping must preserve the named volume'
        execute('start')
        print('Real Compose deploy, stop, persistent-volume retention and start passed.')
    finally:
        if (directory/'compose.json').exists():
            subprocess.run(agent.app_base(directory,identifier)+['down','--volumes'],env=environment,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=60)
