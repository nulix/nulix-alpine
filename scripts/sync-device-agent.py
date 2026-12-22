#!/usr/bin/env python3
"""Copy the public NULIX device agent from a platform checkout into this recipe."""
import argparse
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
AGENT_FILES = ('nulix-agent.py', 'nulix-agent.openrc', 'build-sbom.py')


def sync(platform, root=ROOT):
    platform = Path(platform).resolve()
    public = platform / 'public' / 'device-agent'
    recipe = Path(root).resolve() / 'recipes' / 'ostree-rootfs'
    dockerfile = recipe / 'Dockerfile'
    if dockerfile.is_symlink() or not dockerfile.is_file():
        raise ValueError('The rootfs recipe is unavailable')
    text = dockerfile.read_text()
    if 'COPY nulix-agent/nulix-agent.py' not in text or 'python3 openssl' not in text:
        raise ValueError('The rootfs recipe must install Python/OpenSSL and copy the enrollment agent before syncing.')
    target = recipe / 'nulix-agent'
    target.mkdir(parents=True, exist_ok=True)
    for name in AGENT_FILES:
        source = public / name
        if source.is_symlink() or not source.is_file():
            raise ValueError('Missing public device agent file: ' + name)
        destination = target / name
        shutil.copyfile(source, destination)
        destination.chmod(0o755)
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', help='Path to the NULIX platform checkout')
    args = parser.parse_args()
    try:
        sync(args.platform)
        print('Public device agent synchronized. No device credentials were copied.')
    except (OSError, ValueError) as error:
        parser.exit(1, str(error) + '\n')
