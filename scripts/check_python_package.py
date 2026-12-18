#!/usr/bin/env python3
"""Smoke-test a wheel away from the checkout, without registering any clients."""
import argparse
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import venv
import zipfile


def check(wheel):
    wheel = Path(wheel).resolve()
    plugin_files = ['LICENSE', 'scripts/doctor.py', 'scripts/saygo_mcp.py',
                    '.mcp.json', 'mcp_config.json', '.codex-plugin/plugin.json',
                    '.claude-plugin/plugin.json', '.antigravity-plugin/plugin.json',
                    'skills/device/SKILL.md']
    with zipfile.ZipFile(wheel) as bundle:
        with zipfile.ZipFile(io.BytesIO(bundle.read('saygo/_setup_source.zip'))) as source:
            required = ['pyproject.toml', 'setup.py', 'MANIFEST.in',
                        'scripts/install_agent_plugin.py', 'saygo/setup.py',
                        'saygo/integrations/browser_location.py', 'AGENTS.md',
                        'extensions/saygo-browser/manifest.json']
            required.extend('plugins/saygo-device/' + name for name in plugin_files)
            missing = sorted(set(required) - set(source.namelist()))
            assert not missing, 'Missing setup source files: ' + ', '.join(missing)
            version = json.loads(source.read('distribution/release.json'))['version']
    with tempfile.TemporaryDirectory(prefix='saygo-wheel-check-') as temporary:
        root = Path(temporary)
        environment = root / 'venv'
        venv.EnvBuilder(with_pip=False).create(environment)
        python = environment / ('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
        cli = environment / ('Scripts/saygo.exe' if sys.platform == 'win32' else 'bin/saygo')
        def run(args):
            subprocess.run(list(map(str, args)), cwd=root, check=True)
        run([sys.executable, '-m', 'pip', '--python', python, 'install', f'{wheel}[mcp]'])
        run([cli, '--help'])
        run([cli, 'new', 'example', '--platform', 'browser'])
        feature = root / 'tests/example/cases/example.feature'
        assert '# saygo-target: example' in feature.read_text(encoding='utf-8')
        listed = subprocess.check_output([str(cli), 'list', '--json'], cwd=root, text=True)
        assert [row['target'] for row in json.loads(listed)] == ['example']
        run([cli, 'setup', '--help'])
        managed = root / 'managed'
        run([cli, 'setup', '--client', 'both', '--prepare-only', '--browser', 'none', '--root', managed])
        installed = json.loads((managed / 'installation.json').read_text())
        assert installed['version'] == version
        assert installed['prepared_only'] and not installed['clients'] and installed['bridge'] is None
        market = managed / 'marketplace/plugins/saygo-device'
        server = json.loads((market / '.mcp.json').read_text())['mcpServers']['saygo']
        assert installed['runtime_mode'] == 'package'
        # macOS exposes temporary directories through both /var and /private/var.
        # Check the interpreter's identity and venv directory, not path spelling.
        for executable in (installed['python'], server['command']):
            candidate = Path(executable)
            assert candidate.samefile(python)
            assert candidate.parent.resolve() == python.parent.resolve()
        for name in plugin_files:
            assert (market / name).is_file(), name
        doctor = subprocess.run(
            [str(python), '-I', str(market / 'scripts/doctor.py'),
             '--platform', 'browser', '--profile', 'device', '--json'],
            cwd=root, check=True, capture_output=True, text=True, timeout=30)
        diagnosis = json.loads(doctor.stdout)
        assert diagnosis['profile'] == 'device' and diagnosis['blocking'] == 0, diagnosis
        assert any(item['name'] == 'saygo package' and item['status'] == 'ok'
                   for item in diagnosis['checks']), diagnosis
        assert json.loads((market / '.claude-plugin/plugin.json').read_text())['mcpServers']['saygo'] == server
        assert json.loads((market / 'mcp_config.json').read_text())['mcpServers']['saygo'] == server
        assert (managed / 'browser-extension/manifest.json').is_file()
        run([server['command'], '-I', '-c',
             'import saygo.setup; from saygo.mcp import server; '
             'from saygo.integrations import browser_location, browser_bridge; '
             'from importlib.metadata import version; '
             'assert browser_bridge.VERSION == version("saygo-agent-control")'])
        # Package installs use the wheel's interpreter, including on repeat setup.
        run([cli, 'setup', '--client', 'both', '--prepare-only', '--browser', 'none', '--root', managed])
        repeated = json.loads((managed / 'installation.json').read_text())
        for name in plugin_files:
            assert (market / name).is_file(), name
        assert repeated['runtime_mode'] == 'package'
        assert repeated['python'] == installed['python']
        assert json.loads((market / '.mcp.json').read_text())['mcpServers']['saygo'] == server
        assert not (managed / 'runtimes').exists()
        print('Wheel install, setup, packaged resources, plugin doctor, MCP import and repeat setup: passed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('wheel')
    check(parser.parse_args().wheel)
