"""Managed plugin bundles must work after either client copies them to a cache."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('saygo_plugin_install', ROOT / 'scripts/install_agent_plugin.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class PluginInstallTests(unittest.TestCase):
    def test_upgrade_preserves_extension_id_unless_explicitly_overridden(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = 'a' * 32
            override = 'b' * 32
            installer.write_json(root / 'installation.json',
                                 {'prepared_only': True, 'extension_id': original})
            with patch.object(installer, 'prepare_runtime', return_value=root / 'python'), patch.object(installer, 'source_root', return_value=ROOT):
                args = ['--client', 'codex', '--prepare-only', '--root', str(root), '--archive', str(root / 'release.zip')]
                installer.main(args)
                self.assertEqual(json.loads((root / 'installation.json').read_text())['extension_id'], original)
                installer.main(args + ['--extension-id', override])
                self.assertEqual(json.loads((root / 'installation.json').read_text())['extension_id'], override)

    def test_both_clients_use_same_isolated_runtime_and_skill(self):
        with tempfile.TemporaryDirectory(prefix='saygo plugin ') as tmp:
            root = Path(tmp)
            python = root / 'runtime with spaces/bin/python'
            market = installer.prepare_plugin(ROOT, root, python, 'abc123')
            plugin = market / 'plugins/saygo-device'
            claude = json.loads((plugin / '.claude-plugin/plugin.json').read_text())
            codex = json.loads((plugin / '.codex-plugin/plugin.json').read_text())
            agy = json.loads((plugin / '.antigravity-plugin/plugin.json').read_text())
            mcp = json.loads((plugin / codex['mcpServers']).read_text())
            agy_mcp = json.loads((plugin / 'mcp_config.json').read_text())
            self.assertEqual(claude['mcpServers'], mcp['mcpServers'])
            self.assertEqual(agy_mcp['mcpServers'], mcp['mcpServers'])
            self.assertEqual(agy['version'], codex['version'])
            self.assertNotIn('mcpServers', agy)
            server = mcp['mcpServers']['saygo']
            self.assertEqual(server['command'], str(python))
            self.assertEqual(server['args'], ['-I', str(root/'update.py'), '--root', str(root), '--serve', '--profile', 'device'])
            self.assertTrue((root/'update.py').is_file())
            self.assertEqual((plugin / 'skills/device/SKILL.md').read_bytes(),
                             (ROOT / 'plugins/saygo-device/skills/device/SKILL.md').read_bytes())
            self.assertNotIn('PYTHONPATH', server['env'])
            self.assertEqual(json.loads((plugin / 'managed_runtime.json').read_text())['python'], str(python))

    def test_failed_dependency_install_never_marks_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(installer.venv.EnvBuilder, 'create'), patch.object(installer, 'run', side_effect=OSError('offline')):
                with self.assertRaisesRegex(OSError, 'offline'):
                    installer.prepare_runtime(ROOT, Path(tmp), 'browser,mcp')
            self.assertFalse(list(Path(tmp).rglob('ready.json')))

    def test_client_install_failure_is_propagated(self):
        with patch.object(installer, 'run', side_effect=OSError('plugin install failed')):
            with self.assertRaises(OSError):
                installer.install_client('codex', Path('/tmp/plugin-market'))

    def test_incomplete_source_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, 'Incomplete Saygo source'):
                installer.source_root(tmp, Path(tmp))

    def test_global_package_python_falls_back_to_isolated_managed_runtime(self):
        """PEP 668 / global Python setup must not run pip in global Python or bind MCP to it."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'managed'
            bin_dir = Path(tmp) / 'bin'
            isolated_python = root / 'runtimes/isolated/bin/python'
            isolated_python.parent.mkdir(parents=True)
            isolated_python.write_text('#!/bin/sh\nexit 0\n')
            isolated_python.chmod(0o755)
            global_info = {
                'version': json.loads((ROOT / 'distribution/release.json').read_text())['version'],
                'prefix': '/example/homebrew/python3.15',
                'in_venv': False,
                'managed_runtime': False,
                'is_managed': False,
                'extras_satisfied': True,
            }
            with patch.object(installer, 'source_root', return_value=ROOT), \
                    patch.object(installer, 'inspect_package_python', return_value=global_info), \
                    patch.object(installer, 'prepare_runtime', return_value=isolated_python) as prep, \
                    patch.object(installer, 'install_client'), \
                    patch.object(installer.shutil, 'which', return_value='/example/bin/codex'), \
                    patch.object(installer, 'run') as run_cmd:
                installer.main([
                    '--source', str(ROOT),
                    '--package-python', '/example/homebrew/bin/python3.15',
                    '--client', 'codex',
                    '--browser', 'none',
                    '--root', str(root),
                    '--bin-dir', str(bin_dir),
                    '--no-modify-path',
                ])
            prep.assert_called_once()
            for call in run_cmd.call_args_list:
                self.assertNotIn('/example/homebrew/bin/python3.15', map(str, call.args[0]))
            record = json.loads((root / 'installation.json').read_text())
            self.assertEqual(record['runtime_mode'], 'managed')
            self.assertEqual(record['python'], str(isolated_python))
            mcp = json.loads((Path(record['marketplace']) / 'plugins/saygo-device/.mcp.json').read_text())
            self.assertEqual(mcp['mcpServers']['saygo']['command'], str(isolated_python))
            self.assertTrue((bin_dir / 'saygo').is_file())
            self.assertTrue((bin_dir / 'saygo-mcp').is_file())

    def test_venv_package_python_skips_pip_when_extras_satisfied_and_installs_when_missing(self):
        version = json.loads((ROOT / 'distribution/release.json').read_text())['version']
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'pkg'
            venv_python = Path(tmp) / 'pipx/venvs/saygo/bin/python'
            venv_info = {
                'version': version,
                'prefix': str(venv_python.parent.parent),
                'in_venv': True,
                'managed_runtime': False,
                'is_managed': False,
                'extras_satisfied': True,
            }
            with patch.object(installer, 'source_root', return_value=ROOT), \
                    patch.object(installer, 'inspect_package_python', return_value=venv_info), \
                    patch.object(installer, 'prepare_runtime') as prep, \
                    patch.object(installer, 'run') as run_cmd:
                installer.main([
                    '--source', str(ROOT),
                    '--package-python', str(venv_python),
                    '--client', 'codex',
                    '--prepare-only',
                    '--browser', 'none',
                    '--root', str(root),
                ])
                prep.assert_not_called()
                run_cmd.assert_not_called()
                record = json.loads((root / 'installation.json').read_text())
                self.assertEqual(record['runtime_mode'], 'package')
                self.assertEqual(record['python'], str(venv_python))

                missing_info = {**venv_info, 'extras_satisfied': False}
                with patch.object(installer, 'inspect_package_python', return_value=missing_info):
                    installer.main([
                        '--source', str(ROOT),
                        '--package-python', str(venv_python),
                        '--client', 'codex',
                        '--prepare-only',
                        '--browser', 'none',
                        '--root', str(root),
                    ])
                self.assertEqual(run_cmd.call_count, 1)
                pip_args = list(map(str, run_cmd.call_args.args[0]))
                self.assertEqual(pip_args[:4], [str(venv_python), '-m', 'pip', 'install'])
                self.assertTrue(any(arg.startswith('saygo-agent-control[') and arg.endswith('==' + version)
                                    for arg in pip_args))

    def test_managed_runtime_rerun_via_cli_keeps_managed_mode(self):
        version = json.loads((ROOT / 'distribution/release.json').read_text())['version']
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'managed'
            runtime_python = root / 'runtimes/abc/bin/python'
            managed_info = {
                'version': version,
                'prefix': str(runtime_python.parent.parent),
                'in_venv': True,
                'managed_runtime': True,
                'is_managed': True,
                'extras_satisfied': True,
            }
            with patch.object(installer, 'source_root', return_value=ROOT), \
                    patch.object(installer, 'inspect_package_python', return_value=managed_info), \
                    patch.object(installer, 'prepare_runtime', return_value=runtime_python) as prep, \
                    patch.object(installer, 'run') as run_cmd:
                installer.main([
                    '--source', str(ROOT),
                    '--package-python', str(runtime_python),
                    '--client', 'codex',
                    '--prepare-only',
                    '--browser', 'none',
                    '--root', str(root),
                ])
            prep.assert_called_once()
            run_cmd.assert_not_called()
            record = json.loads((root / 'installation.json').read_text())
            self.assertEqual(record['runtime_mode'], 'managed')

    def test_cli_shims_follow_runtime_activation_preserve_unmanaged_and_uninstall_cleanly(self):
        import os
        import subprocess
        from saygo import updates
        with tempfile.TemporaryDirectory(prefix='saygo shim ') as tmp:
            base = Path(tmp)
            home = base / 'home'; home.mkdir()
            profile = home / '.zshrc'
            profile.write_text('# existing user rc\nexport EDITOR=vim\n')
            root = base / 'root'; root.mkdir()
            bin_dir = home / '.local/bin'
            py1 = base / 'py1.sh'
            py2 = base / 'py2.sh'
            for path, label in ((py1, 'runtime-v1'), (py2, 'runtime-v2')):
                path.write_text(f'#!/bin/sh\nprintf "%s:%s:%s\\n" "{label}" "$SAYGO_INSTALL_ROOT" "$*"\n')
                path.chmod(0o755)
            with patch('pathlib.Path.home', return_value=home), \
                    patch.dict(os.environ, {'SHELL': '/bin/zsh', 'PATH': '/usr/bin:/bin'}, clear=False):
                meta = installer.install_cli_shims(root, py1, bin_dir=bin_dir, modify_path=True)
            self.assertIn('export PATH="$HOME/.local/bin:$PATH" # Managed by Saygo installer', profile.read_text())
            if os.name != 'nt':
                out1 = subprocess.check_output(['/bin/sh', str(bin_dir / 'saygo'), 'doctor', '--json'], text=True).strip()
                self.assertEqual(out1, f'runtime-v1:{root.resolve()}:-m saygo.cli doctor --json')
                updates.write(root / 'installation.json', {'python': str(py1), 'version': '1.0.0'})
                updates.activate(root, {'python': str(py2), 'version': '1.0.1'})
                out2 = subprocess.check_output(['/bin/sh', str(bin_dir / 'saygo'), 'update', '--check'], text=True).strip()
                self.assertEqual(out2, f'runtime-v2:{root.resolve()}:-m saygo.cli update --check')
            # Unmanaged command must never be overwritten or deleted.
            unmanaged_dir = base / 'unmanaged-bin'; unmanaged_dir.mkdir()
            unmanaged = unmanaged_dir / 'saygo'
            unmanaged.write_text('#!/bin/sh\necho custom-pipx\n')
            with patch.dict(os.environ, {'PATH': str(unmanaged_dir)}, clear=False):
                meta2 = installer.install_cli_shims(root, py1, bin_dir=unmanaged_dir, modify_path=False)
            self.assertEqual(unmanaged.read_text(), '#!/bin/sh\necho custom-pipx\n')
            installer.uninstall_cli_shims(root, {'cli_shims': [str(unmanaged), *meta2['cli_shims']]})
            self.assertTrue(unmanaged.is_file())
            self.assertFalse((unmanaged_dir / 'saygo-mcp').exists())
            # Owned shims and PATH profile line are removed cleanly on uninstall while keeping user rc lines.
            installer.uninstall_cli_shims(root, meta)
            self.assertFalse((bin_dir / 'saygo').exists())
            self.assertFalse((bin_dir / 'saygo-mcp').exists())
            self.assertEqual(profile.read_text(), '# existing user rc\nexport EDITOR=vim\n')

    def test_windows_cmd_shim_preserves_exit_code_without_parenthesized_errorlevel(self):
        cmd = installer.render_windows_cmd_shim(Path('/example/root'), Path('C:/Saygo/python.exe'), 'saygo.cli')
        self.assertIn('REM Managed by Saygo installer\r\n', cmd)
        self.assertIn('"%SAYGO_PYTHON%" -m saygo.cli %*\r\nexit /b %ERRORLEVEL%\r\n', cmd)
        self.assertNotIn('( "%SAYGO_PYTHON%"', cmd)

    def test_inspect_package_python_distinguishes_venv_global_and_extras(self):
        import subprocess
        import sys
        expected_version = json.loads((ROOT / 'distribution/release.json').read_text())['version']
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site = base / 'site'; site.mkdir()
            pkg = site / 'saygo'; pkg.mkdir()
            (pkg / '__init__.py').write_text('')
            (pkg / '_setup_source.zip').write_bytes(b'PK\x05\x06' + b'\x00' * 18)
            dist = site / f'saygo_agent_control-{expected_version}.dist-info'; dist.mkdir()
            (dist / 'METADATA').write_text(
                'Metadata-Version: 2.1\n'
                'Name: saygo-agent-control\n'
                f'Version: {expected_version}\n'
                'Provides-Extra: mcp\n'
                'Provides-Extra: mobile\n'
                'Requires-Dist: mcp>=1.2,<3; extra == "mcp"\n'
                'Requires-Dist: nonexistent-saygo-extra-pkg>=1.0; extra == "mobile"\n'
            )
            wrapper = base / 'fake-py.sh'
            wrapper.write_text(
                f'#!/bin/sh\n'
                f'if [ "$1" = "-I" ]; then shift; fi\n'
                f'cd "{base}" && PYTHONPATH="{site}" exec "{sys.executable}" "$@"\n'
            )
            wrapper.chmod(0o755)
            info_missing = installer.inspect_package_python(wrapper, ROOT, base / 'root', ['mcp', 'mobile'])
            self.assertEqual(info_missing['version'], expected_version)
            self.assertFalse(info_missing['extras_satisfied'])
            self.assertFalse(info_missing['is_managed'])


if __name__ == '__main__':
    unittest.main()
