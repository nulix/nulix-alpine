import copy
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
spec=importlib.util.spec_from_file_location('app_agent',Path(__file__).resolve().parents[1]/'recipes/ostree-rootfs/nulix-agent/nulix-agent.py')
agent=importlib.util.module_from_spec(spec);spec.loader.exec_module(agent)

class ApplicationAgentTests(unittest.TestCase):
    def valid(self):
        return {'services':{'web':{'image':'nginx:alpine','restart':'unless-stopped','ports':['8080:80/tcp'],'volumes':['data:/data']}},'volumes':{'data':{}}}
    def test_policy_is_enforced_again_on_the_device(self):
        agent.app_validate(self.valid())
        for field,value in [('privileged',True),('network_mode','host'),('env_file','/etc/passwd'),('build','.'),('devices',['/dev/sda']),('cap_add',['SYS_ADMIN']),('volumes',['/var/run/docker.sock:/var/run/docker.sock'])]:
            model=self.valid();model['services']['web'][field]=value
            with self.assertRaises(agent.AgentError):agent.app_validate(model)
        model=self.valid();model['volumes']['data']={'external':True}
        with self.assertRaises(agent.AgentError):agent.app_validate(model)
    def test_environment_never_interpolates_host_values(self):
        model=self.valid();model['services']['web']['environment']={'TOKEN':'literal$$HOME'}
        agent.app_validate(model)
        model['services']['web']['environment']['TOKEN']='${HOME}'
        with self.assertRaises(agent.AgentError):agent.app_validate(model)
        self.assertNotIn('DOCKER_HOST',agent.app_environment())
        self.assertEqual(agent.app_environment()['COMPOSE_DISABLE_ENV_FILE'],'1')
    def test_compose_projects_are_scoped_to_the_managed_uuid(self):
        command=agent.app_base(Path('/private-state/app'),'12345678-1234-4234-8234-123456789abc')
        self.assertEqual(command[command.index('--project-name')+1],'nulix-12345678123442348234123456789abc')
        self.assertEqual(command[command.index('--env-file')+1],'/dev/null')
    def test_reports_include_only_expected_services_not_environment_or_logs(self):
        from types import SimpleNamespace
        payload=[{'Service':'web','State':'running','Health':'healthy','Command':'secret-value','Labels':{'TOKEN':'secret'}}]
        with patch.object(agent.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(payload))):
            report=agent.app_observation(Path('/state'),'12345678-1234-4234-8234-123456789abc',{'services':['web'],'installed':True})
        self.assertEqual(report['state'],'running');self.assertNotIn('secret',json.dumps(report))
    def test_stop_retains_definition_and_never_removes_volumes(self):
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory);app_id='12345678-1234-4234-8234-123456789abc';target=state/'applications'/app_id;target.mkdir(parents=True)
            (target/'compose.json').write_text(json.dumps(self.valid()));(target/'manifest.json').write_text(json.dumps({'services':['web'],'installed':True}))
            file=state/'command.json';file.write_text(json.dumps({'id':app_id,'applicationId':app_id,'action':'stop','compose':self.valid(),'expiresAt':(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat()}))
            def directory(path):
                Path(path).mkdir(mode=0o700,parents=True,exist_ok=True);return Path(path)
            with patch.object(agent.os,'geteuid',return_value=0),patch.object(agent,'private_dir',side_effect=directory),patch.object(agent,'compose_available',return_value=True),patch.object(agent,'app_command') as commands,patch.object(agent,'app_observation',return_value={'state':'stopped'}):
                agent.apply_application_command(state,file)
            args=[call.args[0] for call in commands.call_args_list]
            self.assertTrue(any('stop' in row for row in args));self.assertFalse(any('down' in row or '--volumes' in row for row in args))
            self.assertTrue((target/'compose.json').exists());self.assertEqual(json.loads((state/'application-operation.json').read_text())['status'],'succeeded')
    def test_unknown_or_privileged_payload_cannot_reach_docker(self):
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory);identifier='12345678-1234-4234-8234-123456789abc';model=self.valid();model['services']['web']['privileged']=True
            file=state/'command.json';file.write_text(json.dumps({'id':identifier,'applicationId':identifier,'action':'deploy','compose':model,'expiresAt':(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat()}))
            with patch.object(agent.os,'geteuid',return_value=0),patch.object(agent,'app_command') as commands:
                agent.apply_application_command(state,file)
                commands.assert_not_called()
            self.assertEqual(json.loads((state/'application-operation.json').read_text())['error'],'policy')

if __name__=='__main__':unittest.main()
