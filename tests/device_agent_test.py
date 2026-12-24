import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('agent', Path(__file__).resolve().parents[1] / 'recipes/ostree-rootfs/nulix-agent/nulix-agent.py')
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)

class AgentTests(unittest.TestCase):
    def archive(self, directory, entries):
        file = Path(directory) / 'repo.tar.gz'
        with tarfile.open(file, 'w:gz') as tar:
            for name, content, kind in entries:
                member = tarfile.TarInfo(name)
                if kind == 'link':
                    member.type = tarfile.SYMTYPE
                    member.linkname = '/etc/passwd'
                    tar.addfile(member)
                else:
                    member.size = len(content)
                    tar.addfile(member, io.BytesIO(content))
        return file

    def test_cli_version_reports_agent_version(self):
        out = io.StringIO()
        with patch('sys.stdout', out), self.assertRaises(SystemExit) as result:
            agent.main(['--version'])
        self.assertEqual(result.exception.code, 0)
        self.assertEqual(out.getvalue().strip(), 'nulix-agent ' + agent.VERSION)

    def test_archive_cannot_escape_or_write_symlinks(self):
        for name, kind in [('ostree-repo/../../escape', 'file'), ('/tmp/escape', 'file'), ('ostree-repo/objects/aa/link', 'link')]:
            with tempfile.TemporaryDirectory() as directory:
                with self.assertRaises(agent.AgentError):
                    agent.extract_repository(self.archive(directory, [(name, b'bad', kind)]), Path(directory) / 'destination', 1000)
                self.assertFalse((Path(directory) / 'escape').exists())

    def test_only_objects_imported_and_ignored_metadata_counts_toward_limit(self):
        name = 'ostree-repo/objects/aa/' + 'b' * 62 + '.commit'
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / 'destination'
            file = self.archive(directory, [(name, b'object', 'file'), ('ostree-repo/config', b'untrusted-config', 'file')])
            agent.extract_repository(file, destination, 1000)
            self.assertEqual((destination / 'objects/aa' / ('b' * 62 + '.commit')).read_bytes(), b'object')
            self.assertFalse((destination / 'config').exists())
            with self.assertRaises(agent.AgentError):
                agent.extract_repository(file, Path(directory) / 'other', 3)

    def test_network_and_docker_report_excludes_loopback_and_secrets(self):
        def output(args, *other):
            if args[0] == 'ip':
                return json.dumps([{'ifname':'eth0','addr_info':[{'local':'192.168.1.20'},{'local':'127.0.0.1'},{'local':'fe80::1'}]}])
            return json.dumps({'ID':'a'*64,'Names':'my-app','Image':'example/app:1','State':'running','Status':'Up 2 minutes','Command':'secret','Labels':'password=secret'})
        with patch.object(agent, 'output', side_effect=output), patch.object(agent.shutil, 'which', return_value='/bin/docker'):
            result = agent.telemetry()
        self.assertEqual(result['addresses'], [{'interface':'eth0','address':'192.168.1.20'}])
        self.assertEqual(result['docker']['status'], 'available')
        self.assertNotIn('secret', json.dumps(result))

    def test_default_boot_prunes_deployments_beyond_active_and_rollback(self):
        status = '\n'.join([
            '* nulix ' + 'a'*64 + '.0',
            '    Version: 2.0.0',
            '  nulix ' + 'b'*64 + '.0 (rollback)',
            '    Version: 1.0.0',
            '  nulix ' + 'c'*64 + '.0',
            '    Version: 0.9.0',
            '  nulix ' + 'd'*64 + '.0',
        ])
        calls=[]
        def output(args, *other):
            calls.append(args)
            return status if args == ['ostree','admin','status'] else ''
        with patch.object(agent,'output',side_effect=output):
            removed=agent.prune_deployments()
        self.assertEqual(removed,['d'*64,'c'*64])
        self.assertEqual([row for row in calls if 'undeploy' in row],[['ostree','admin','undeploy','3'],['ostree','admin','undeploy','2']])

    def test_pruning_skips_staged_pending_and_rollback_boots(self):
        statuses=[
            '* nulix ' + 'a'*64 + '.0\n  nulix ' + 'b'*64 + '.0 (rollback)\n  nulix ' + 'c'*64 + '.0 (staged)',
            '* nulix ' + 'a'*64 + '.0 (rollback)\n  nulix ' + 'b'*64 + '.0\n  nulix ' + 'c'*64 + '.0',
            '  nulix ' + 'a'*64 + '.0\n* nulix ' + 'b'*64 + '.0\n  nulix ' + 'c'*64 + '.0',
        ]
        for status in statuses:
            with patch.object(agent,'output',return_value=status) as output:
                self.assertEqual(agent.prune_deployments(),[])
                self.assertFalse(any('undeploy' in call.args[0] for call in output.call_args_list))

    def test_deployment_maintenance_runs_once_per_boot(self):
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory)
            with patch.object(agent,'read_optional',return_value='boot-1'), patch.object(agent,'prune_deployments',return_value=['a'*64]) as prune:
                agent.maintain_deployments(state)
                agent.maintain_deployments(state)
            self.assertEqual(prune.call_count,1)
            self.assertEqual(json.loads((state/'deployment-maintenance.json').read_text())['bootId'],'boot-1')

    def test_deployment_rejects_bad_instruction_without_spawning(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(agent.subprocess, 'Popen') as spawn:
            with self.assertRaises(agent.AgentError):
                agent.start_deployment(Path(directory), {'id':'bad','url':'http://unsafe'})
            spawn.assert_not_called()

    def test_corrupt_download_never_reaches_ostree_or_reboot(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            command = {'id':'a'*8+'-aaaa-4aaa-8aaa-'+'a'*12,'commit':'a'*64,'sha256':'b'*64,'size':7,'url':'https://storage.example/repo','reboot':True}
            file = state / 'command.json'
            file.write_text(json.dumps(command))
            response = io.BytesIO(b'corrupt')
            with patch.object(agent.os, 'geteuid', return_value=0), patch.object(agent, 'current_commit', return_value='c'*64), patch.object(agent.urllib.request, 'build_opener') as opener, patch.object(agent, 'update_command') as command_runner:
                opener.return_value.open.return_value = response
                agent.apply_deployment(state, file)
                command_runner.assert_not_called()
            result = json.loads((state / 'deployment.json').read_text())
            self.assertEqual((result['status'], result['error']), ('failed','checksum'))

    def test_interrupted_download_resumes_only_with_matching_range(self):
        class PartialResponse(io.BytesIO):
            status = 206
            headers = {'Content-Range': 'bytes 3-5/6'}

        payload = b'abcdef'
        deployment = {'url':'https://storage.example/repo', 'size':len(payload)}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'archive'
            with patch.object(agent.urllib.request, 'build_opener') as opener, patch.object(agent.time, 'sleep'):
                fetch = opener.return_value.open
                fetch.side_effect = [io.BytesIO(b'abc'), PartialResponse(b'def')]
                digest = agent.download_archive(deployment, path)
                self.assertIsNone(fetch.call_args_list[0].args[0].get_header('Range'))
                self.assertEqual(fetch.call_args_list[1].args[0].get_header('Range'), 'bytes=3-')
                self.assertEqual(path.read_bytes(), payload)
                self.assertEqual(digest, agent.hashlib.sha256(payload).hexdigest())

                PartialResponse.headers = {'Content-Range': 'bytes 2-5/6'}
                fetch.side_effect = [io.BytesIO(b'abc'), PartialResponse(b'cdef')]
                with self.assertRaises(agent.AgentError):
                    agent.download_archive(deployment, Path(directory) / 'bad-range')

    def test_resume_restarts_if_storage_ignores_range(self):
        payload = b'abcdef'
        deployment = {'url':'https://storage.example/repo', 'size':len(payload)}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'archive'
            with patch.object(agent.urllib.request, 'build_opener') as opener, patch.object(agent.time, 'sleep'):
                opener.return_value.open.side_effect = [io.BytesIO(b'xyz'), io.BytesIO(payload)]
                digest = agent.download_archive(deployment, path)
            self.assertEqual(path.read_bytes(), payload)
            self.assertEqual(digest, agent.hashlib.sha256(payload).hexdigest())

    def test_booted_commit_uses_default_sysroot_status(self):
        from types import SimpleNamespace
        expected = 'a' * 64
        result = SimpleNamespace(returncode=0, stdout='* nulix ' + expected + '.0\n    Version: 1.2.3\n')
        with patch.object(agent.subprocess, 'run', return_value=result) as run:
            self.assertEqual(agent.current_commit(), expected)
            self.assertEqual(run.call_args.args[0], ['ostree', 'admin', 'status'])

    def test_preflight_failure_is_not_reported_as_download(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            instruction = {'id':'a'*8+'-aaaa-4aaa-8aaa-'+'a'*12,'commit':'a'*64}
            file = state / 'command.json';file.write_text(json.dumps(instruction))
            with patch.object(agent.os, 'geteuid', return_value=0), patch.object(agent, 'current_commit', return_value=None), patch.object(agent.urllib.request, 'build_opener') as opener:
                agent.apply_deployment(state,file)
                opener.assert_not_called()
            self.assertEqual(json.loads((state / 'deployment.json').read_text())['error'],'not-ostree')

    def test_update_must_keep_a_compatible_agent(self):
        for version, compatible in [('0.2.0',False), ('0.2.1',True), ('0.3.0',True)]:
            with patch.object(agent, 'output', return_value='VERSION = "' + version + '"\n'):
                if compatible:
                    agent.ensure_update_agent('/repo','a'*64)
                else:
                    with self.assertRaises(agent.AgentError):
                        agent.ensure_update_agent('/repo','a'*64)

    def test_staging_uses_exact_commit_and_retains_previous_deployment(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            payload = b'repo'
            instruction = {'id':'a'*8+'-aaaa-4aaa-8aaa-'+'a'*12,'commit':'a'*64,'sha256':agent.hashlib.sha256(payload).hexdigest(),'size':len(payload),'url':'https://storage.example/repo','reboot':False}
            file = state / 'command.json';file.write_text(json.dumps(instruction))
            with patch.object(agent.os, 'geteuid', return_value=0), patch.object(agent, 'current_commit', return_value='c'*64), patch.object(agent.urllib.request, 'build_opener') as opener, patch.object(agent, 'extract_repository'), patch.object(agent, 'ensure_update_agent'), patch.object(agent, 'update_command') as commands:
                opener.return_value.open.return_value = io.BytesIO(payload)
                agent.apply_deployment(state,file)
            args = [call.args[0] for call in commands.call_args_list]
            self.assertTrue(any('pull-local' in row and '--untrusted' in row for row in args))
            self.assertIn(['ostree','admin','--sysroot=/sysroot','deploy','--os=nulix','--retain-rollback',instruction['commit']],args)
            self.assertFalse(any('/sbin/reboot' in row for row in args))
            self.assertEqual(json.loads((state / 'deployment.json').read_text())['status'],'staged')

class FleetEnrollmentAgentTests(unittest.TestCase):
    def config(self):
        return {"schemaVersion":2,"batchId":"11111111-1111-4111-8111-111111111111","fleetId":"22222222-2222-4222-8222-222222222222","endpoint":"https://devices.example.test","token":"nulix_batch_"+"a"*43}

    def test_one_factory_image_creates_unique_ids_and_retains_each_id_and_key_on_retry(self):
        ids=[]
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for number in range(2):
                state=agent.private_dir(root/str(number));file=root/(str(number)+'.json');file.write_text(json.dumps(self.config()))
                calls=[]
                def reject(data,route,body,identity=None):
                    calls.append(body)
                    raise agent.AgentError('temporary gateway failure')
                with patch.object(agent,'post',side_effect=reject):
                    with self.assertRaises(agent.AgentError):agent.enroll(state,file)
                    key=(state/'pending/client.key').read_text()
                    with self.assertRaises(agent.AgentError):agent.enroll(state,file)
                    self.assertEqual((state/'pending/client.key').read_text(),key)
                self.assertEqual(calls[0]['deviceId'],calls[1]['deviceId'])
                self.assertEqual(calls[0]['batchId'],self.config()['batchId'])
                self.assertIsNotNone(agent.UUID.fullmatch(calls[0]['deviceId']))
                self.assertNotIn('deviceId',json.loads(file.read_text()))
                ids.append(calls[0]['deviceId'])
            self.assertNotEqual(ids[0],ids[1])

    def test_batch_bootstrap_rejects_wrong_schema_token_and_fleet(self):
        with tempfile.TemporaryDirectory() as directory:
            file=Path(directory)/'config.json'
            for invalid in [{**self.config(),'fleetId':'bad'},{**self.config(),'batchId':'bad'},{**self.config(),'token':'nulix_enroll_'+'a'*43}]:
                file.write_text(json.dumps(invalid))
                with self.assertRaises(agent.AgentError):agent.bootstrap(file)

if __name__ == '__main__':
    unittest.main()
