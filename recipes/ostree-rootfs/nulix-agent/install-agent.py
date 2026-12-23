#!/usr/bin/env python3
"""Install a native agent hotfix without changing device enrollment or applications."""
import argparse
import fcntl
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source',default=str(Path(__file__).with_name('nulix-agent.py')))
args=parser.parse_args()
if os.geteuid()!=0:raise SystemExit('Run this installer as root.')
source=Path(args.source).read_text()
compile(source,args.source,'exec')
version=re.search(r'^VERSION\s*=\s*[\'"](\d+\.\d+\.\d+)[\'"]',source,re.MULTILINE)
if not version:raise SystemExit('The source is not a versioned NULIX agent.')
state=Path('/var/lib/nulix');state.mkdir(mode=0o700,parents=True,exist_ok=True)
if state.is_symlink() or state.stat().st_uid!=0:raise SystemExit('The device state directory must be owned by root.')
state.chmod(0o700)
locks=[]
try:
    lock=open(state/'update.lock','a+')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);locks.append(lock)
except BlockingIOError:raise SystemExit('An OS or application worker is active. Wait before upgrading the agent.')
service=Path('/etc/init.d/nulix-agent')
original=service.read_text();mode=stat.S_IMODE(service.stat().st_mode)
if not re.search(r'^command_args=',original,re.MULTILINE):raise SystemExit('The existing agent service has no command_args setting.')
directory=state/'agent';directory.mkdir(mode=0o700,exist_ok=True)
if directory.is_symlink() or directory.stat().st_uid!=0:raise SystemExit('The agent directory must be owned by root.')
directory.chmod(0o700)
def write(file,content,permissions=0o600):
    temporary=file.with_name(file.name+'.install.tmp')
    fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,permissions)
    try:
        with os.fdopen(fd,'w') as output:output.write(content);output.flush();os.fsync(output.fileno())
        os.replace(temporary,file)
    finally:temporary.unlink(missing_ok=True)
backup=directory/'initd.before-hotfix'
if not backup.exists():write(backup,original)
write(directory/'nulix-agent.py',source)
launcher='''import os,re,sys
from pathlib import Path
paths=[Path('/usr/libexec/nulix-agent.py'),Path('/var/lib/nulix/agent/nulix-agent.py')]
candidates=[]
for index,path in enumerate(paths):
 if not path.is_file() or path.is_symlink():continue
 info=path.stat()
 if info.st_uid!=0 or info.st_mode&0o022:continue
 match=re.search(r'^VERSION\\s*=\\s*[\\\'"](\\d+)\\.(\\d+)\\.(\\d+)[\\\'"]',path.read_text()[:8192],re.MULTILINE)
 if match:candidates.append((tuple(map(int,match.groups())),-index,path))
if not candidates:raise SystemExit('No trusted native agent is installed.')
chosen=max(candidates)[2]
os.execv(sys.executable,[sys.executable,str(chosen),'run','--state-dir','/var/lib/nulix','--bootstrap','/mnt/boot/nulix-enrollment.json'])
'''
compile(launcher,'launch.py','exec')
write(directory/'launch.py',launcher)
updated=re.sub(r'^command_args=.*$', 'command_args="/var/lib/nulix/agent/launch.py"',original,count=1,flags=re.MULTILINE)
stopped=False
try:
    result=subprocess.run(['rc-service','nulix-agent','stop'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20)
    if result.returncode:raise RuntimeError('The existing agent service could not be stopped.')
    stopped=True
    try:
        lock=open(state/'agent.lock','a+')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);locks.append(lock)
    except BlockingIOError:raise RuntimeError('Another agent is still running.')
    write(service,updated,mode)
    for lock in reversed(locks):fcntl.flock(lock,fcntl.LOCK_UN);lock.close()
    result=subprocess.run(['rc-service','nulix-agent','start'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=20)
    if result.returncode:raise RuntimeError('The new agent service could not start.')
except Exception:
    for lock in reversed(locks):
        if not lock.closed:fcntl.flock(lock,fcntl.LOCK_UN);lock.close()
    if stopped:
        write(service,original,mode)
        subprocess.run(['rc-service','nulix-agent','start'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20)
    raise SystemExit('Agent upgrade failed. The prior service configuration was retained.')
print('Installed native agent '+version[1]+'. Existing identity and applications were retained.')
print('OpenRC will prefer a newer packaged agent automatically after future OS updates.')
