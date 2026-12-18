"""Prepare a project-local development MCP for Codex and Antigravity, never in user configuration."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys

from install_agent_plugin import prepare_runtime, parse_toml, write_codex_config, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mobile', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if not (root / '.git').exists():
        parser.error('Development installation requires a source checkout')
    config = root / '.codex' / 'config.toml'
    old = config.read_text() if config.exists() else ''
    start = '# BEGIN SAYGO DEVELOPMENT\n'
    end = '# END SAYGO DEVELOPMENT\n'
    if start in old:
        left, tail = old.split(start, 1)
        _, right = tail.split(end, 1)
        clean = left + right
    else:
        clean = old
    existing = parse_toml(clean)
    if 'saygo' in existing.get('mcp_servers', {}) or 'saygo-device@saygo-managed' in existing.get('plugins', {}):
        parser.error('Project already has independent Saygo configuration; left unchanged')
    extras = ['mcp']
    if args.mobile:
        extras.append('mobile')
    if sys.platform == 'win32':
        extras.append('windows')
    elif sys.platform == 'darwin':
        extras.append('mac')
    python = prepare_runtime(root, root / '.saygo-dev', ','.join(extras))
    block = (start + '[plugins."saygo-device@saygo-managed"]\nenabled = false\n\n'
             '[mcp_servers.saygo]\ncommand = ' + json.dumps(str(python)) + '\n'
             'args = ' + json.dumps(['-I', str(root/'scripts/development_mcp.py'), '--profile', 'device']) + '\n' + end)
    updated = clean.rstrip() + '\n\n' + block
    parse_toml(updated)
    write_codex_config(config, old, updated)
    dev_server = {
        'command': str(python),
        'args': ['-I', str(root / 'scripts/development_mcp.py'), '--profile', 'device'],
        'env': {'PYTHONUNBUFFERED': '1'},
    }
    agents_mcp = root / '.agents' / 'mcp_config.json'
    agents_data = json.loads(agents_mcp.read_text(encoding='utf-8')) if agents_mcp.exists() else {}
    existing_agy = agents_data.get('mcpServers', {}).get('saygo')
    expected_script = str(root / 'scripts/development_mcp.py')
    if existing_agy is not None and expected_script not in existing_agy.get('args', []):
        parser.error('Project .agents/mcp_config.json already has independent Saygo configuration; left unchanged')
    if agents_mcp.exists():
        backup = agents_mcp.with_name('mcp_config.json.before-saygo')
        if not backup.exists():
            fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(agents_mcp.read_bytes())
    agents_data.setdefault('mcpServers', {})['saygo'] = dev_server
    write_json(agents_mcp, agents_data)
    for skill_name in ('saygo-device', 'device'):
        skill = root / '.agents' / 'skills' / skill_name
        skill.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root/'plugins/saygo-device/skills/device/SKILL.md', skill/'SKILL.md')
    print('Development MCP configured only in ' + str(config) + ' and ' + str(agents_mcp))
    print('User MCP, native host registration and browser connection were not changed.')


if __name__ == '__main__':
    main()
