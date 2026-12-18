import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from saygo.cli import build_parser, main
from saygo.commands import background
from saygo.qa import cases


class CommandTests(unittest.TestCase):
    def test_help_does_not_import_qa_agent(self):
        result = subprocess.run([sys.executable, '-c',
            "from saygo.cli import build_parser; import sys; build_parser(); assert 'saygo.qa.agent' not in sys.modules"],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_command_handlers_cover_all_families(self):
        parser = build_parser()
        commands = ['init', 'new demo --platform android', 'list --json', 'run example',
                    'mcp doctor', 'device focus --session example', 'probes list', 'status', 'figma frames example']
        for command in commands:
            with self.subTest(command=command):
                args = parser.parse_args(command.split())
                self.assertTrue(callable(args.handler))
        self.assertEqual(parser.parse_args(['workflow', 'status', 'example']).command, 'workflow')

    def test_scaffold_and_discover_from_entry_point(self):
        checkout = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory).resolve()
            env = {**os.environ, "PYTHONPATH": str(checkout)}

            def cli(*args):
                return subprocess.run([sys.executable, "-m", "saygo.cli", *args],
                                      cwd=project, env=env, capture_output=True, text=True)

            name = "cli-scaffold-example"
            new = cli("new", name, "--platform", "browser", "--url", "https://example.test")
            self.assertEqual(new.returncode, 0, new.stderr)
            target = project / "tests" / name
            self.assertTrue(target.is_dir(), new.stdout)
            self.assertIn("https://example.test", (target / "README.md").read_text())
            feature = (target / "cases/example.feature").read_text()
            self.assertIn("# saygo-target: " + name, feature)
            self.assertIn("# saygo-platform: browser", feature)
            listed = cli("list", "--json")
            self.assertEqual([row["target"] for row in json.loads(listed.stdout)], [name])
            with patch.object(Path, "cwd", return_value=project):
                resolved, root = cases._resolve_test_target(name)
                self.assertEqual(len(resolved), 2)
                self.assertEqual(root, target)
            self.assertNotEqual(cli("new", name, "--platform", "ios").returncode, 0)
            forced = cli("new", name, "--platform", "ios", "--force")
            self.assertEqual(forced.returncode, 0, forced.stderr)
            self.assertIn("# saygo-platform: ios", (target / "cases/example.feature").read_text())

    def test_force_rejects_parent_and_template_names(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sentinel = root / "existing" / "keep"
            sentinel.parent.mkdir()
            sentinel.write_text("keep")
            tests = root / "tests"
            tests.mkdir()
            (tests / "alias").symlink_to(sentinel.parent, target_is_directory=True)
            for name in ("../existing", "_template", "..", "alias", str(sentinel.parent)):
                with self.subTest(name=name), patch.object(Path, "cwd", return_value=root), \
                     self.assertRaises(SystemExit):
                    main(["new", name, "--platform", "browser", "--force"])
            self.assertEqual(sentinel.read_text(), "keep")

    def test_background_report_resolution_updates_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = root / 'report.html'
            report.write_text('example')
            log = root / 'output.log'
            log.write_text(f'报告已保存: {report}\n')
            meta = {'report': '__auto__', 'log': str(log)}
            self.assertEqual(background._resolve_report_path(meta, root), str(report))
            self.assertEqual(json.loads((root / 'meta.json').read_text())['report'], str(report))
