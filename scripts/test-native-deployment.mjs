import {spawn} from 'node:child_process'
import {fileURLToPath} from 'node:url'
import path from 'node:path'
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..')
const agent=process.env.NULIX_AGENT_PATH||path.resolve(root,'..','nulix-alpine','recipes/ostree-rootfs/nulix-agent/nulix-agent.py')
const args=['run','--rm','--mount',`type=bind,source=${path.join(root,'tests/fixtures/native-deployment.sh')},target=/smoke.sh,readonly`,'--mount',`type=bind,source=${agent},target=/agent.py,readonly`,'alpine:3.22','sh','/smoke.sh']
const child=spawn('docker',args,{stdio:'inherit',shell:false})
child.on('error',error=>{console.error(error.message);process.exitCode=1})
child.on('exit',code=>{process.exitCode=code||0})
