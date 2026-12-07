import hashlib
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('latest_installer', Path(__file__).resolve().parents[2]/'scripts/install_saygo.py')
installer = importlib.util.module_from_spec(spec); spec.loader.exec_module(installer)


class LatestInstallerTests(unittest.TestCase):
    def release(self, number, beta=False):
        name='install-saygo-'+number+'.py'
        return {'tag_name':'v'+number, 'prerelease':beta, 'assets':[{
            'name':name, 'browser_download_url':'https://github.com/WilliamSkyWalker/saygo/releases/download/v'+number+'/'+name,
            'digest':'sha256:'+hashlib.sha256(b'installer').hexdigest()}]}

    def test_latest_semver_and_stable_channel(self):
        with patch.object(installer,'fetch',return_value=json.dumps([self.release('0.9.0'),self.release('0.10.0',True)]).encode()):
            self.assertEqual(installer.latest()['tag_name'],'v0.10.0')
            self.assertEqual(installer.latest('stable')['tag_name'],'v0.9.0')

    def test_download_verifies_and_passes_arguments(self):
        with patch.object(installer,'fetch',side_effect=[json.dumps([self.release('0.10.0')]).encode(),b'installer']), patch.object(installer.subprocess,'call',return_value=0) as run:
            self.assertEqual(installer.main(['--auto-update','--client','codex']),0)
            self.assertEqual(run.call_args.args[0][2:],['--auto-update','--client','codex','--update-channel','beta'])

    def test_corrupt_installer_is_never_executed(self):
        with patch.object(installer,'fetch',side_effect=[json.dumps([self.release('0.10.0')]).encode(),b'corrupt']), patch.object(installer.subprocess,'call') as run:
            with self.assertRaisesRegex(ValueError,'SHA256 mismatch'): installer.main([])
            run.assert_not_called()

    def test_check_does_not_download_or_execute(self):
        with patch.object(installer,'fetch',return_value=json.dumps([self.release('0.10.0')]).encode()) as fetch, patch.object(installer.subprocess,'call') as run:
            installer.main(['--check']); self.assertEqual(fetch.call_count,1); run.assert_not_called()

    def test_backfills_cli_shims_for_legacy_release_installer_without_forwarding_new_flags(self):
        import os
        import tempfile
        root_repo = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            install_root = base / 'agent-plugin'; install_root.mkdir()
            bin_dir = base / 'bin'
            fake_py = base / 'python'
            fake_py.write_text('#!/bin/sh\nexit 0\n')
            fake_py.chmod(0o755)

            def fake_call(argv):
                self.assertNotIn('--bin-dir', argv)
                self.assertNotIn('--no-modify-path', argv)
                (install_root / 'installation.json').write_text(json.dumps({
                    'version': '1.0.0',
                    'python': str(fake_py),
                    'runtime_mode': 'managed',
                    'prepared_only': False,
                }))
                return 0

            with patch.object(installer, 'fetch', side_effect=[
                json.dumps([self.release('1.0.0')]).encode(),
                b'installer',
            ]), patch.object(installer.subprocess, 'call', side_effect=fake_call):
                rc = installer.main([
                    '--channel', 'stable',
                    '--client', 'codex',
                    '--root', str(install_root),
                    '--bin-dir', str(bin_dir),
                    '--no-modify-path',
                ])
            self.assertEqual(rc, 0)
            self.assertTrue((bin_dir / 'saygo').is_file())
            self.assertTrue((bin_dir / 'saygo-mcp').is_file())
            saved = json.loads((install_root / 'installation.json').read_text())
            self.assertIn(str((bin_dir / 'saygo').resolve()), saved['cli_shims'])

            # Verify install.sh and install.ps1 stay byte-for-byte synced across scripts/ and website-project/
            sh_script = (root_repo / 'scripts/install.sh').read_text(encoding='utf-8')
            ps1_script = (root_repo / 'scripts/install.ps1').read_text(encoding='utf-8')
            py_source = (root_repo / 'scripts/install_saygo.py').read_text(encoding='utf-8')
            self.assertEqual(sh_script, (root_repo / 'website-project/install.sh').read_text(encoding='utf-8'))
            self.assertEqual(ps1_script, (root_repo / 'website-project/install.ps1').read_text(encoding='utf-8'))
            self.assertIn(py_source, sh_script)
            self.assertIn(py_source, ps1_script)

            if os.name != 'nt':
                import subprocess
                # Verify install.sh piped via stdin skips Python < 3.10 and defaults to --channel stable
                fake_bin = base / 'fake-path'; fake_bin.mkdir()
                old_py = fake_bin / 'python3'
                old_py.write_text('#!/bin/sh\nexit 1\n')
                old_py.chmod(0o755)
                good_py = base / 'good-python'
                good_py.write_text(
                    '#!/bin/sh\n'
                    'if [ "$1" = "-I" ]; then exit 0; fi\n'
                    'shift\n'
                    'printf "%s\\n" "$*"\n'
                )
                good_py.chmod(0o755)
                recorder = base / 'bootstrap.py'; recorder.write_text('')
                proc = subprocess.run(
                    ['/bin/sh', '-s', '--', '--check'],
                    input=sh_script,
                    text=True,
                    capture_output=True,
                    check=True,
                    env={
                        **os.environ,
                        'PATH': f'{fake_bin}:/usr/bin:/bin',
                        'SAYGO_PYTHON': str(good_py),
                        'SAYGO_CLIENT': 'codex',
                        'SAYGO_BOOTSTRAP_SCRIPT': str(recorder),
                    },
                )
                self.assertEqual(proc.stdout.strip(), '--channel stable --client codex --check')
