import importlib.util,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('inspection_agent',Path(__file__).resolve().parents[1]/'recipes/ostree-rootfs/nulix-agent/nulix-agent.py')
agent=importlib.util.module_from_spec(spec);spec.loader.exec_module(agent)
class InspectionTests(unittest.TestCase):
 def test_redaction_and_utf8_bounds(self):
  value=agent.redact_log('\x1b[31mAuthorization: Bearer secret-value password=hidden nulix_'+'a'*43)
  self.assertNotIn('secret-value',value);self.assertNotIn('hidden',value);self.assertNotIn('a'*43,value);self.assertNotIn('\x1b',value)
  self.assertLessEqual(len(agent.redact_log('界'*400).encode()),300)
 def test_log_source_cannot_be_a_command_or_file(self):
  with tempfile.TemporaryDirectory() as directory:
   with self.assertRaises(agent.AgentError):agent.read_log_batch(Path(directory),{'source':'/etc/shadow'}, {})
   with self.assertRaises(agent.AgentError):agent.read_log_batch(Path(directory),{'source':'applications','applicationId':'../../etc'}, {})
 def test_inspection_retries_pending_batch_without_losing_entries(self):
  identity='00000000-0000-4000-8000-000000000001'
  with tempfile.TemporaryDirectory() as directory:
   with patch.object(agent,'read_optional',return_value=identity),patch.object(agent,'read_log_batch',return_value=([{'time':'now','level':'info','message':'hello'}],False)) as reader,patch.object(agent,'post') as post:
    instruction={'log':{'id':identity,'sequence':0,'source':'system'}}
    agent.send_inspection(Path(directory),{'deviceId':identity},None,instruction)
    agent.send_inspection(Path(directory),{'deviceId':identity},None,instruction)
    self.assertEqual(reader.call_count,1);self.assertEqual(post.call_args_list[0].args[2],post.call_args_list[1].args[2])
    instruction['log']['sequence']=1
    agent.send_inspection(Path(directory),{'deviceId':identity},None,instruction)
    self.assertEqual(reader.call_count,2)
 def test_kernel_log_deduplicates_already_received_lines(self):
  with patch.object(agent,'bounded_log_command',return_value=(['[1.0] boot','[2.0] ready'],False)):
   cache={};rows,_=agent.read_log_batch(Path('/unused'),{'source':'kernel'},cache);self.assertEqual(len(rows),2)
   rows,_=agent.read_log_batch(Path('/unused'),{'source':'kernel'},cache);self.assertEqual(rows,[])
 def test_continuous_logs_replay_identical_batch_after_upload_failure(self):
  device_id='00000000-0000-4000-8000-000000000001'
  line={'time':'2026-11-16T09:00:00Z','level':'info','message':'hello'}
  with tempfile.TemporaryDirectory() as directory:
   state=Path(directory)
   with patch.object(agent,'continuous_file_logs',return_value=([line],False)) as reader,patch.object(agent,'read_log_batch',return_value=([],False)),patch.object(agent,'post',side_effect=[agent.AgentError('offline'),{'accepted':True}]) as post:
    with self.assertRaises(agent.AgentError):
     agent.send_continuous_logs(state,{'deviceId':device_id},None,[],device_id)
    agent.send_continuous_logs(state,{'deviceId':device_id},None,[],device_id)
    self.assertEqual(reader.call_count,2)
    self.assertEqual(post.call_args_list[0].args[2],post.call_args_list[1].args[2])
    self.assertNotIn('pending',agent.read_json(state/'continuous-log-cursor.json'))
 def test_continuous_file_logs_wait_for_a_complete_line(self):
  with tempfile.TemporaryDirectory() as directory:
   log=Path(directory)/'messages'
   log.write_bytes(b'complete\npart')
   cache={}
   with patch.object(agent,'Path',return_value=log):
    rows,_=agent.continuous_file_logs('system',cache)
    self.assertEqual([row['message'] for row in rows],['complete'])
    with log.open('ab') as stream: stream.write(b'ial\n')
    rows,_=agent.continuous_file_logs('system',cache)
    self.assertEqual([row['message'] for row in rows],['partial'])
if __name__=='__main__':unittest.main()
