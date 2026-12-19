#!/usr/bin/env python3
"""Bootstrap one image execution from the platform using GitHub OIDC.

No enrollment credential, source revision, component tag, or upload URL is a
workflow input. Those are supplied by the platform after authentication.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

FILES = {'runner.py', 'component-assets.py', 'resolve-machine-assets.py',
         'resolve-builder-image.py', 'nulix-agent.py'}


def validate_bundle(value, destination):
    if value.get('schemaVersion') != 1 or not isinstance(value.get('files'), list) or len(value['files']) != len(FILES):
        raise ValueError('Invalid executor bundle')
    seen = set()
    verified = []
    for entry in value['files']:
        name = entry.get('name')
        if name not in FILES or name in seen or not re.fullmatch(r'[a-f0-9]{64}', entry.get('sha256', '')):
            raise ValueError('Unexpected executor file')
        seen.add(name)
        content = base64.b64decode(entry['content'], validate=True)
        if len(content) > 500000 or hashlib.sha256(content).hexdigest() != entry['sha256']:
            raise ValueError('Executor checksum mismatch')
        verified.append((name, content))
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, content in verified:
        file = destination / name
        file.write_bytes(content)
        file.chmod(0o600)


def main():
    os.umask(0o077)
    request_id = os.environ['NULIX_IMAGE_REQUEST_ID']
    uuid.UUID(request_id)
    operation = os.environ['NULIX_IMAGE_OPERATION']
    if operation not in ('build-os', 'provision-image'):
        raise ValueError('Invalid image operation')
    parsed = urllib.parse.urlparse(os.environ['NULIX_IMAGE_PLATFORM'])
    if parsed.scheme != 'https' or parsed.username or parsed.password or parsed.path not in ('', '/') or parsed.query or parsed.fragment:
        raise ValueError('Use an HTTPS platform origin')
    origin = urllib.parse.urlunparse((parsed.scheme, parsed.netloc, '', '', '', ''))
    oidc_url = os.environ['ACTIONS_ID_TOKEN_REQUEST_URL']
    oidc_url += ('&' if '?' in oidc_url else '?') + urllib.parse.urlencode({'audience': origin + '/os-image/' + request_id})
    request = urllib.request.Request(oidc_url, headers={'Authorization': 'Bearer ' + os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']})
    with urllib.request.urlopen(request, timeout=20) as response:
        token = json.loads(response.read(65536))['value']
    if not isinstance(token, str) or len(token) > 20000:
        raise ValueError('Invalid workflow token')
    print('::add-mask::' + token, flush=True)
    request = urllib.request.Request(origin + '/api/internal/os-image?' + urllib.parse.urlencode({'request_id': request_id}), headers={'Authorization': 'Bearer ' + token, 'User-Agent': 'NULIX-Image-Runner/1'})
    with urllib.request.urlopen(request, timeout=30) as response:
        raw = response.read(2000001)
        if len(raw) > 2000000:
            raise ValueError('Executor bundle is too large')
        bundle = json.loads(raw)
    root = Path(os.environ['RUNNER_TEMP']) / ('nulix-image-' + request_id)
    executor = root / 'executor'
    validate_bundle(bundle, executor)
    environment = os.environ.copy()
    environment.update(NULIX_OS_PLATFORM=origin, NULIX_OS_API_PATH='/api/internal/os-image',
                       NULIX_IMAGE_OIDC='1', NULIX_OS_WORK_DIR=str(root / 'work'),
                       NULIX_OS_BUILDER='nulix-os')
    args = [sys.executable, str(executor / 'runner.py'), '--once', request_id, operation]
    if '--fail' in sys.argv[1:]:
        args.append('--fail')
    subprocess.run(args, env=environment, check=True)


if __name__ == '__main__':
    try:
        main()
    except urllib.error.HTTPError as error:
        # Control responses may contain signed URLs; never print response bodies.
        print('Platform image request failed (HTTP ' + str(error.code) + ').', file=sys.stderr)
        sys.exit(1)
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError):
        print('Platform image execution could not finish. Check platform build status.', file=sys.stderr)
        sys.exit(1)
