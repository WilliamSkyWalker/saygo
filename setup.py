"""Include the managed installer's allowlisted source in installed wheels."""
import importlib.util
from pathlib import Path
import shutil
from setuptools import setup
from setuptools.command.build_py import build_py


class BuildWithSetupSource(build_py):
    def run(self):
        super().run()
        root = Path(__file__).resolve().parent
        spec = importlib.util.spec_from_file_location('saygo_release_builder', root / 'scripts/build_release.py')
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        package = Path(self.build_lib) / 'saygo'
        for path in builder.target_template_files():
            target = package / '_target_template' / path.relative_to(root / 'tests' / '_template')
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        destination = package / '_setup_source.zip'
        builder.archive(destination, {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in builder.source_files()
        })


setup(cmdclass={'build_py': BuildWithSetupSource})
