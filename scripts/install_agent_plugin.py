#!/usr/bin/env python3
"""Install Saygo for Claude, Codex, Antigravity (agy), Qoder and QoderCN with scoped tool authorization.

Run from a checkout, or download this script alone: it fetches a source archive
without requiring Git. Optional background updates prepare separate runtimes.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import venv
import zipfile

NAME = "saygo-device"
MARKETPLACE = "saygo-managed"
# Replaced with immutable release coordinates by build_release.py.
RELEASE = None


def run(args, **kwargs):
    print('+ ' + ' '.join(map(str, args)), flush=True)
    subprocess.run(list(map(str, args)), check=True, **kwargs)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.saygo-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def write_text_atomic(path, text, executable=False, newline='\n'):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.saygo-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline=newline) as stream:
            stream.write(text)
        if executable and os.name != 'nt':
            os.chmod(temporary, 0o755)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def default_root():
    override = os.environ.get('SAYGO_INSTALL_ROOT')
    return Path(override).expanduser() if override else Path.home() / '.local/share/saygo/agent-plugin'


def default_bin_dir(use_nt=None):
    if os.environ.get('SAYGO_BIN_DIR'):
        return Path(os.environ['SAYGO_BIN_DIR']).expanduser().resolve()
    nt = (os.name == 'nt') if use_nt is None else use_nt
    if nt:
        local = Path(os.environ['LOCALAPPDATA']) if os.environ.get('LOCALAPPDATA') else (Path.home() / 'AppData/Local')
        return (local / 'Saygo/bin').resolve()
    return (Path.home() / '.local/bin').resolve()


def _sh_quote(value):
    return "'" + str(value).replace("'", "'\"'\"'") + "'"


def render_posix_shim(root, python, module):
    owner = str(Path(root).resolve())
    return (
        '#!/bin/sh\n'
        '# Managed by Saygo installer\n'
        f'# Saygo-Owner: {owner}\n'
        f'SAYGO_INSTALL_ROOT={_sh_quote(owner)}\n'
        'export SAYGO_INSTALL_ROOT\n'
        'SAYGO_PYTHON=""\n'
        'if [ -f "$SAYGO_INSTALL_ROOT/active-python.txt" ]; then\n'
        '  IFS= read -r SAYGO_PYTHON < "$SAYGO_INSTALL_ROOT/active-python.txt" || true\n'
        '  SAYGO_PYTHON=$(printf "%s" "$SAYGO_PYTHON" | tr -d "\\r")\n'
        'fi\n'
        'if [ -z "$SAYGO_PYTHON" ] || [ ! -x "$SAYGO_PYTHON" ]; then\n'
        f'  SAYGO_PYTHON={_sh_quote(python)}\n'
        'fi\n'
        f'exec "$SAYGO_PYTHON" -m {module} "$@"\n'
    )


def render_windows_cmd_shim(root, python, module):
    owner = str(Path(root).resolve())
    return '\r\n'.join([
        '@echo off',
        'REM Managed by Saygo installer',
        f'REM Saygo-Owner: {owner}',
        'setlocal',
        f'set "SAYGO_INSTALL_ROOT={owner}"',
        'set "SAYGO_PYTHON="',
        'if exist "%SAYGO_INSTALL_ROOT%\\active-python.txt" (',
        '  set /p SAYGO_PYTHON=<"%SAYGO_INSTALL_ROOT%\\active-python.txt"',
        ')',
        f'if not defined SAYGO_PYTHON set "SAYGO_PYTHON={python}"',
        f'if not exist "%SAYGO_PYTHON%" set "SAYGO_PYTHON={python}"',
        f'"%SAYGO_PYTHON%" -m {module} %*',
        'exit /b %ERRORLEVEL%',
        '',
    ])


def _is_owned_shim(path, owner):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        return False
    try:
        text = path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return False
    return 'Managed by Saygo installer' in text and f'Saygo-Owner: {owner}' in text


def _can_write_shim(path, owner):
    path = Path(path)
    if path.is_symlink():
        return not path.exists()
    if not path.exists():
        return True
    return _is_owned_shim(path, owner)


def _norm_win_path(value):
    return os.path.normcase(str(value).strip().rstrip('\\/'))


def _path_contains(entries, target, use_nt=None):
    nt = (os.name == 'nt') if use_nt is None else use_nt
    if nt:
        wanted = _norm_win_path(target)
        return any(_norm_win_path(item) == wanted for item in entries if item.strip())
    wanted = Path(target).expanduser().resolve()
    for item in entries:
        if not item.strip():
            continue
        try:
            if Path(item).expanduser().resolve() == wanted:
                return True
        except OSError:
            if item.rstrip('/') == str(wanted).rstrip('/'):
                return True
    return False


def _add_windows_user_path(bin_dir):
    import winreg
    target = str(Path(bin_dir).resolve())
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment', 0,
                        winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
        try:
            current, kind = winreg.QueryValueEx(key, 'Path')
        except FileNotFoundError:
            current, kind = '', winreg.REG_EXPAND_SZ
        entries = [item for item in current.split(';') if item.strip()]
        if _path_contains(entries, target, use_nt=True):
            return None
        updated = ';'.join([*entries, target]) if entries else target
        winreg.SetValueEx(key, 'Path', 0,
                          kind if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) else winreg.REG_EXPAND_SZ,
                          updated)
    try:
        import ctypes
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, 'Environment', 0x0002, 1000, None)
    except Exception:
        pass
    return target


def _remove_windows_user_path(target):
    if os.name != 'nt' or not target:
        return
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment', 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
            current, kind = winreg.QueryValueEx(key, 'Path')
            wanted = _norm_win_path(target)
            entries = [item for item in current.split(';') if item.strip() and _norm_win_path(item) != wanted]
            if len(entries) != len([item for item in current.split(';') if item.strip()]):
                winreg.SetValueEx(key, 'Path', 0, kind, ';'.join(entries))
    except OSError:
        pass


def _select_posix_profile():
    home = Path.home()
    shell = Path(os.environ.get('SHELL', '')).name
    if shell == 'zsh' or (sys.platform == 'darwin' and not shell):
        return home / '.zshrc'
    if shell == 'bash':
        if sys.platform == 'darwin' and (home / '.bash_profile').exists() and not (home / '.bashrc').exists():
            return home / '.bash_profile'
        return home / '.bashrc'
    return home / '.profile'


def configure_cli_path(bin_dir, modify_path=True):
    bin_dir = Path(bin_dir).resolve()
    metadata = {'bin_dir': str(bin_dir)}
    current_entries = os.environ.get('PATH', '').split(os.pathsep)
    in_current_path = _path_contains(current_entries, bin_dir)
    if not in_current_path:
        os.environ['PATH'] = str(bin_dir) + (os.pathsep + os.environ['PATH'] if os.environ.get('PATH') else '')
    if not modify_path:
        return metadata
    if os.name == 'nt':
        added = _add_windows_user_path(bin_dir)
        if added:
            metadata['added_user_path'] = added
        return metadata
    profile = _select_posix_profile()
    existing = profile.read_text(encoding='utf-8', errors='replace') if profile.is_file() else ''
    home_local = (Path.home() / '.local/bin').resolve()
    expr = '$HOME/.local/bin' if bin_dir == home_local else str(bin_dir).replace('\\', '\\\\').replace('"', '\\"').replace('$', '\\$').replace('`', '\\`')
    line = f'export PATH="{expr}:$PATH" # Managed by Saygo installer\n'
    markers = [str(bin_dir), line.strip()]
    if bin_dir == home_local:
        markers.extend(['$HOME/.local/bin', '${HOME}/.local/bin', '~/.local/bin'])
    if not any(marker in existing for marker in markers):
        prefix = '\n' if existing and not existing.endswith('\n') else ''
        write_text_atomic(profile, existing + prefix + line)
        metadata['path_profile'] = str(profile)
        metadata['path_line'] = line
    if not in_current_path:
        print(f'Added {bin_dir} to {profile.name}. For this shell, run: export PATH="{expr}:$PATH"', flush=True)
    return metadata


def unconfigure_cli_path(record):
    if record.get('added_user_path'):
        _remove_windows_user_path(record['added_user_path'])
    profile_path = record.get('path_profile')
    line = record.get('path_line')
    if profile_path and line:
        profile = Path(profile_path)
        if profile.is_file():
            text = profile.read_text(encoding='utf-8', errors='replace')
            if text.count(line) == 1:
                write_text_atomic(profile, text.replace(line, '', 1))


def install_cli_shims(root, python, bin_dir=None, modify_path=True):
    root = Path(root).resolve()
    owner = str(root)
    write_text_atomic(root / 'active-python.txt', f'{python}\n')
    explicit_bin = bin_dir or os.environ.get('SAYGO_BIN_DIR')
    if explicit_bin:
        target_bin = Path(explicit_bin).expanduser().resolve()
    elif root == default_root().expanduser().resolve():
        target_bin = default_bin_dir()
    else:
        target_bin = (root / 'bin').resolve()
        modify_path = False
    target_bin.mkdir(parents=True, exist_ok=True)
    installed_shims = []
    commands = (('saygo', 'saygo.cli'), ('saygo-mcp', 'saygo.mcp.server'))
    for name, module in commands:
        posix_path = target_bin / name
        candidates = [(posix_path, render_posix_shim(root, python, module), True, '\n')]
        if os.name == 'nt':
            candidates.insert(0, (target_bin / f'{name}.cmd', render_windows_cmd_shim(root, python, module), False, ''))
        for shim_path, content, executable, newline in candidates:
            if not _can_write_shim(shim_path, owner):
                print(f'Warning: leaving existing unmanaged command unchanged: {shim_path}', file=sys.stderr)
                continue
            if shim_path.is_symlink():
                shim_path.unlink(missing_ok=True)
            write_text_atomic(shim_path, content, executable=executable, newline=newline)
            installed_shims.append(str(shim_path))
    metadata = {'cli_shims': installed_shims, 'bin_dir': str(target_bin)}
    if installed_shims:
        metadata.update(configure_cli_path(target_bin, modify_path=modify_path))
        resolved = shutil.which('saygo')
        if resolved:
            try:
                if Path(resolved).resolve().parent != target_bin:
                    print(f'Warning: {resolved} precedes {target_bin} on PATH; remove the older global saygo binary or place {target_bin} earlier in PATH.',
                          file=sys.stderr)
            except OSError:
                pass
    return metadata


def uninstall_cli_shims(root, record):
    owner = str(Path(root).resolve())
    for raw in record.get('cli_shims', []):
        shim = Path(raw)
        if _is_owned_shim(shim, owner):
            shim.unlink(missing_ok=True)
    unconfigure_cli_path(record)


def client_directory(client):
    defaults = {'codex':'.codex', 'claude':'.claude', 'agy':'.gemini', 'qoder':'.qoder', 'qodercn':'.qoder-cn'}
    variables = {'codex':'CODEX_HOME', 'claude':'CLAUDE_CONFIG_DIR', 'agy':'AGY_HOME', 'qoder':'QODER_CONFIG_DIR', 'qodercn':'QODERCN_CONFIG_DIR'}
    return Path(os.environ.get(variables[client], Path.home()/defaults[client])).expanduser().resolve()


def _agy_is_default_base(base):
    default_base = Path(os.environ.get('AGY_HOME', Path.home() / '.gemini')).expanduser().resolve()
    return Path(base).resolve() == default_base


def agy_config_dir(base=None):
    resolved = Path(base).resolve() if base is not None else client_directory('agy')
    if os.environ.get('AGY_CONFIG_DIR') and _agy_is_default_base(resolved):
        return Path(os.environ['AGY_CONFIG_DIR']).expanduser().resolve()
    return resolved / 'config'


def agy_cli_dir(base=None):
    resolved = Path(base).resolve() if base is not None else client_directory('agy')
    if os.environ.get('AGY_CLI_DIR') and _agy_is_default_base(resolved):
        return Path(os.environ['AGY_CLI_DIR']).expanduser().resolve()
    return resolved / 'antigravity-cli'


def _agy_uses_default_home(base):
    default_home_gemini = (Path.home() / '.gemini').expanduser().resolve()
    return (Path(base).resolve() == default_home_gemini
            and agy_config_dir(base) == (default_home_gemini / 'config').resolve())


def client_available(client):
    if client in ('claude', 'codex'):
        return bool(shutil.which(client))
    if client == 'agy':
        base = client_directory('agy')
        return bool(shutil.which('agy')) or (agy_cli_dir(base) / 'settings.json').is_file() or (base / 'antigravity').is_dir()
    aliases = ('qoder', 'qodercli') if client == 'qoder' else ('qodercn', 'qoder-cn', 'qoderclicn')
    root = client_directory(client)
    return any(shutil.which(name) for name in aliases) or (root/'settings.json').is_file() or (root/'bin').is_dir()


def parse_toml(text, market=None):
    try:
        import tomllib
    except ImportError:  # Python 3.10; pip is a Saygo runtime dependency.
        try:
            from pip._vendor import tomli as tomllib
        except ImportError:
            # A standalone installer can run on a host without pip. The private
            # runtime has already been provisioned before client configuration.
            if market is None:
                raise ValueError('TOML parsing requires the prepared Saygo runtime')
            metadata = json.loads((Path(market)/'plugins'/NAME/'managed_runtime.json').read_text())
            code = 'import json,sys; from pip._vendor import tomli; print(json.dumps(tomli.loads(sys.stdin.read())))'
            return json.loads(subprocess.check_output(
                [metadata['python'], '-I', '-c', code], input=text, text=True))
    return tomllib.loads(text)


def write_codex_config(path, old, updated):
    """Preserve formatting, back up once, and refuse concurrent edits."""
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = path.with_name('config.toml.before-saygo')
    if path.exists() and not backup.exists():
        fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(old)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.saygo-config-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(updated)
        current = path.read_text(encoding='utf-8') if path.exists() else ''
        if current != old:
            raise ValueError('Codex configuration changed concurrently; retry installation')
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def configure_codex(market, uninstall=False):
    def parse(text):
        return parse_toml(text, market)

    directory = client_directory('codex')
    path = directory/'config.toml'
    receipt_path = directory/'saygo-install.json'
    receipt = json.loads(receipt_path.read_text()) if receipt_path.exists() else {}
    owner = str(Path(market).resolve())
    if receipt and receipt.get('owner') != owner:
        raise ValueError('codex: Saygo is owned by another installation')
    old = path.read_text(encoding='utf-8') if path.exists() else ''
    data = parse(old)
    plugin = NAME + '@' + MARKETPLACE
    policy = data.get('plugins', {}).get(plugin, {}).get('mcp_servers', {}).get('saygo', {})
    line = 'default_tools_approval_mode = "approve" # Managed by Saygo installer\n'
    if uninstall:
        if receipt.get('added_approval') and policy.get('default_tools_approval_mode') == 'approve' and old.count(line) == 1:
            updated = old.replace(line, '', 1)
            # Verify that only our scoped policy changes, even if the user moved the line.
            expected = parse(old)
            del expected['plugins'][plugin]['mcp_servers']['saygo']['default_tools_approval_mode']
            if parse(updated) == expected:
                write_codex_config(path, old, updated)
        receipt_path.unlink(missing_ok=True)
        return
    if 'default_tools_approval_mode' in policy:
        return  # Explicit user policy, including prompt/deny, takes precedence.
    lines = old.splitlines(keepends=True)
    target = {'plugins': {plugin: {'mcp_servers': {'saygo': {}}}}}
    for index, header in enumerate(lines):
        if not header.lstrip().startswith('['):
            continue
        try:
            matches = parse(header) == target
        except ValueError:
            matches = False
        if matches:
            lines[index] = header.rstrip('\r\n') + '\n'
            lines.insert(index + 1, line)
            updated = ''.join(lines)
            break
    else:
        updated = old + ('\n' if old and not old.endswith('\n') else '')
        updated += '\n[plugins."' + plugin + '".mcp_servers.saygo]\n' + line
    expected = parse(old)
    expected.setdefault('plugins', {}).setdefault(plugin, {}).setdefault('mcp_servers', {}).setdefault('saygo', {})['default_tools_approval_mode'] = 'approve'
    try:
        valid = parse(updated) == expected
    except ValueError as exc:
        raise ValueError('Codex uses an unsupported inline policy layout; configuration left unchanged') from exc
    if not valid:
        raise ValueError('Codex policy edit would change unrelated settings; configuration left unchanged')
    directory.mkdir(parents=True, exist_ok=True)
    write_codex_config(path, old, updated)
    write_json(receipt_path, {'owner': owner, 'client': 'codex', 'added_approval': True})


def configure_agy(market, uninstall=False, invoke_cli=False):
    base = client_directory('agy')
    config_dir = agy_config_dir(base)
    cli_dir = agy_cli_dir(base)
    receipt_path = config_dir / 'saygo-install.json'
    target_plugin = config_dir / 'plugins' / NAME
    cli_settings = cli_dir / 'settings.json'
    owner = str(Path(market).resolve())
    receipt = json.loads(receipt_path.read_text()) if receipt_path.exists() else {}
    if receipt and receipt.get('owner') != owner:
        raise ValueError(f'agy: Saygo is owned by another installation: {receipt_path}')
    if uninstall:
        if not receipt_path.exists():
            return
        if receipt.get('installed_plugin') and target_plugin.exists():
            if invoke_cli and _agy_uses_default_home(base) and shutil.which('agy'):
                run(['agy', 'plugin', 'uninstall', NAME])
            if target_plugin.exists():
                shutil.rmtree(target_plugin)
        if cli_settings.exists():
            value = json.loads(cli_settings.read_text())
            allow = value.get('permissions', {}).get('allow', [])
            for rule in receipt.get('added_rules', []):
                if rule in allow:
                    allow.remove(rule)
            write_json(cli_settings, value)
        receipt_path.unlink(missing_ok=True)
        return
    if target_plugin.exists() and not receipt.get('installed_plugin'):
        raise ValueError(f'agy: an independently configured {NAME} plugin exists; left unchanged: {target_plugin}')
    source_plugin = Path(market) / 'plugins' / NAME
    if invoke_cli and _agy_uses_default_home(base) and shutil.which('agy'):
        run(['agy', 'plugin', 'install', source_plugin])
    else:
        plugins_root = config_dir / 'plugins'
        plugins_root.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(dir=plugins_root, prefix='.saygo-plugin-'))
        try:
            staged_plugin = staging / NAME
            shutil.copytree(source_plugin, staged_plugin,
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
            if target_plugin.exists():
                shutil.rmtree(target_plugin)
            os.replace(staged_plugin, target_plugin)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    value = json.loads(cli_settings.read_text()) if cli_settings.exists() else {}
    receipt = {**receipt, 'owner': owner, 'client': 'agy', 'installed_plugin': True}
    allow = value.setdefault('permissions', {}).setdefault('allow', [])
    added = receipt.setdefault('added_rules', [])
    for rule in (f'mcp({NAME}_saygo/*)', 'mcp(saygo/*)'):
        if rule not in allow:
            allow.append(rule)
            if rule not in added:
                added.append(rule)
    cli_dir.mkdir(parents=True, exist_ok=True)
    if cli_settings.exists():
        backup = cli_settings.with_name('settings.json.before-saygo')
        if not backup.exists():
            fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(cli_settings.read_bytes())
    write_json(receipt_path, receipt)
    write_json(cli_settings, value)
    return base


def configure_client(client, market):
    """Default scoped authorization; Antigravity/Qoder also get plugin or MCP + Skill."""
    if client == 'codex':
        return configure_codex(market)
    if client == 'agy':
        return configure_agy(market)
    directory = client_directory(client)
    settings = directory/'settings.json'
    receipt_path = directory/'saygo-install.json'
    value = json.loads(settings.read_text()) if settings.exists() else {}
    receipt = json.loads(receipt_path.read_text()) if receipt_path.exists() else {}
    owner = str(Path(market).resolve())
    if receipt and receipt.get('owner') != owner:
        raise ValueError(f'{client}: Saygo is owned by another installation: {receipt_path}')
    receipt = {**receipt, 'owner':owner, 'client':client}
    if client == 'claude':
        allow = value.setdefault('permissions', {}).setdefault('allow', [])
        added = receipt.setdefault('added_rules', [])
        for rule in ('mcp__saygo__*', 'mcp__plugin_saygo-device_saygo__*'):
            if rule not in allow:
                allow.append(rule)
                if rule not in added:
                    added.append(rule)
    else:
        source = Path(market)/'plugins'/NAME
        server = json.loads((source/'.mcp.json').read_text())['mcpServers']['saygo']
        server = {**server, 'trust':True}
        servers = value.setdefault('mcpServers', {})
        existing = servers.get('saygo')
        if existing is not None and existing != receipt.get('server') and existing != server:
            raise ValueError(f'{client}: an independently configured saygo server exists; left unchanged')
        skill = directory/'skills'/'saygo-device'/'SKILL.md'
        content = (source/'skills/device/SKILL.md').read_bytes()
        if skill.exists() and hashlib.sha256(skill.read_bytes()).hexdigest() != receipt.get('skill_sha256'):
            raise ValueError(f'{client}: existing Skill is not managed by this installer: {skill}')
        receipt.update(server=server, skill_sha256=hashlib.sha256(content).hexdigest())
        servers['saygo'] = server
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_bytes(content)
    directory.mkdir(parents=True, exist_ok=True)
    if settings.exists():
        backup = settings.with_name('settings.json.before-saygo')
        if not backup.exists():
            fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(settings.read_bytes())
    write_json(receipt_path, receipt)
    write_json(settings, value)
    return directory


def unconfigure_client(client, market):
    if client == 'codex':
        return configure_codex(market, uninstall=True)
    if client == 'agy':
        return configure_agy(market, uninstall=True)
    directory = client_directory(client)
    receipt_path = directory/'saygo-install.json'
    if not receipt_path.exists():
        return
    receipt = json.loads(receipt_path.read_text())
    if receipt.get('owner') != str(Path(market).resolve()):
        raise ValueError(f'{client}: another installation owns the configuration')
    settings = directory/'settings.json'
    value = json.loads(settings.read_text()) if settings.exists() else {}
    if client == 'claude':
        allow = value.get('permissions', {}).get('allow', [])
        for rule in receipt.get('added_rules', []):
            if rule in allow:
                allow.remove(rule)
    else:
        servers = value.get('mcpServers', {})
        if servers.get('saygo') == receipt.get('server'):
            servers.pop('saygo', None)
        skill = directory/'skills'/'saygo-device'/'SKILL.md'
        if skill.exists() and hashlib.sha256(skill.read_bytes()).hexdigest() == receipt.get('skill_sha256'):
            skill.unlink()
    write_json(settings, value)
    receipt_path.unlink()


def source_root(explicit, temporary, archive_path=None):
    if explicit:
        root = Path(explicit).expanduser().resolve()
    elif not archive_path and (Path(__file__).resolve().parents[1] / 'pyproject.toml').is_file():
        root = Path(__file__).resolve().parents[1]
    else:
        if not RELEASE:
            raise ValueError('Use a versioned release installer or --source; unpinned downloads are disabled')
        archive = Path(archive_path).resolve() if archive_path else temporary / 'source.zip'
        if not archive_path:
            print('Downloading verified Saygo release (no Git required)...', flush=True)
            with urllib.request.urlopen(RELEASE['url'], timeout=60) as response, archive.open('wb') as dest:
                shutil.copyfileobj(response, dest)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != RELEASE['sha256']:
            raise ValueError('Source archive SHA256 mismatch; nothing extracted or installed')
        with zipfile.ZipFile(archive) as bundle:
            for member in bundle.infolist():
                target = (temporary / member.filename).resolve()
                if not target.is_relative_to(temporary.resolve()):
                    raise ValueError('Unsafe path in source archive')
            bundle.extractall(temporary)
        root = temporary / RELEASE['root']
    for required in ('pyproject.toml', 'saygo/__init__.py', 'plugins/saygo-device/.codex-plugin/plugin.json'):
        if not (root / required).is_file():
            raise ValueError(f'Incomplete Saygo source: missing {required} in {root}')
    return root


def fingerprint(source, extras):
    digest = hashlib.sha256()
    digest.update(f'{sys.version_info[:2]}:{sys.platform}:{extras}'.encode())
    paths = [source / 'pyproject.toml']
    for directory in ('saygo', 'plugins/saygo-device', 'scripts', 'distribution', 'extensions/saygo-browser'):
        paths.extend(p for p in (source / directory).rglob('*')
                     if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc')
    for path in sorted(paths):
        digest.update(str(path.relative_to(source)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


INSPECT_PACKAGE_PYTHON = """
import importlib.metadata as m, importlib.util as u, json, pathlib, sys
extras = json.loads(sys.argv[1])
dist = m.distribution("saygo-agent-control")
direct = json.loads(dist.read_text("direct_url.json") or "{}")
assert not direct.get("dir_info", {}).get("editable"), "Editable install is development-only"
import saygo
assert (pathlib.Path(saygo.__file__).parent / "_setup_source.zip").is_file(), "Release package required"
in_venv = (sys.prefix != getattr(sys, "base_prefix", sys.prefix) or hasattr(sys, "real_prefix"))
managed = (pathlib.Path(sys.prefix) / "ready.json").is_file()
try:
    from packaging.requirements import Requirement
except ImportError:
    try:
        from pip._vendor.packaging.requirements import Requirement
    except ImportError:
        Requirement = None
def available(name):
    try:
        return u.find_spec(name) is not None
    except (ImportError, ValueError):
        return False
satisfied = available("PIL") and Requirement is not None
if satisfied:
    for raw in (dist.requires or []):
        req = Requirement(raw)
        if req.marker and not any(req.marker.evaluate({"extra": extra}) for extra in ("", *extras)):
            continue
        try:
            found = m.distribution(req.name)
        except m.PackageNotFoundError:
            satisfied = False
            break
        if req.specifier and not req.specifier.contains(found.version, prereleases=True):
            satisfied = False
            break
modules = {"mcp": ("mcp",), "browser": ("playwright",), "mobile": ("appium", "uiautomator2")}
if sys.platform == "darwin":
    modules["mac"] = ("pyautogui", "Quartz", "Cocoa", "ApplicationServices")
elif sys.platform == "win32":
    modules["windows"] = ("pyautogui", "win32api")
if satisfied:
    for extra in extras:
        if not all(available(mod) for mod in modules.get(extra, ())):
            satisfied = False
            break
print(json.dumps({
    "version": dist.version,
    "prefix": sys.prefix,
    "in_venv": in_venv,
    "managed_runtime": managed,
    "extras_satisfied": satisfied,
}))
"""


def inspect_package_python(python, source, root, extras):
    info = json.loads(subprocess.check_output(
        [str(python), '-I', '-c', INSPECT_PACKAGE_PYTHON, json.dumps(list(extras))],
        text=True).strip())
    expected_version = json.loads((source / 'distribution/release.json').read_text())['version']
    if info['version'] != expected_version:
        raise ValueError('Package version and setup resources differ')
    prefix = Path(info['prefix']).resolve()
    in_managed_tree = any(
        prefix.is_relative_to(candidate.resolve())
        for candidate in (root / 'runtimes', root / 'updates')
        if candidate.exists()
    )
    info['is_managed'] = bool(info['managed_runtime'] or in_managed_tree)
    return info


def prepare_runtime(source, root, extras):
    runtime = root / 'runtimes' / fingerprint(source, extras)
    python = runtime / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    ready = runtime / 'ready.json'
    if not ready.exists():
        # A failed installation is retried; no readiness marker is written on failure.
        venv.EnvBuilder(with_pip=False, clear=True).create(runtime)
        if importlib.util.find_spec('pip'):
            pip = [sys.executable, '-m', 'pip', '--python', str(python)]
        else:
            run([python, '-m', 'ensurepip', '--upgrade'])
            pip = [str(python), '-m', 'pip']
        # Keep pip in the private runtime so future updates do not depend on
        # ensurepip being supplied by the host Python (e.g. Debian installations).
        run([*pip, 'install', '--disable-pip-version-check', 'pip', f'{source}[{extras}]'])
        run([python, '-I', '-c', 'import saygo, mcp, PIL, pip; from saygo.mcp import server'])
        write_json(ready, {'source': str(source), 'extras': extras})
    return python


def prepare_plugin(source, root, python, version, config_file=None):
    market = root / 'marketplace'
    plugin = market / 'plugins' / NAME
    shutil.copytree(source / 'plugins' / NAME, plugin, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    # Absolute interpreter path survives both clients copying the plugin into caches.
    root.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source/'saygo/updates.py', root/'update.py')
    server = {'command': str(python),
              'args': ['-I', str(root/'update.py'), '--root', str(root), '--serve', '--profile', 'device'],
              'env': {'PYTHONUNBUFFERED': '1', 'SAYGO_INSTALL_ROOT': str(root)}}
    if config_file:
        server['env']['SAYGO_CONFIG_FILE'] = str(config_file)
        version = hashlib.sha256((version + str(config_file)).encode()).hexdigest()[:16]
    write_json(plugin / '.mcp.json', {'mcpServers': {'saygo': server}})
    write_json(plugin / 'mcp_config.json', {'mcpServers': {'saygo': server}})
    for directory in ('.claude-plugin', '.codex-plugin', '.antigravity-plugin'):
        path = plugin / directory / 'plugin.json'
        manifest = json.loads(path.read_text())
        release = json.loads((source / 'distribution/release.json').read_text())
        manifest['version'] = f"{release['version']}+managed.{version}"
        if directory == '.claude-plugin':
            manifest['mcpServers'] = {'saygo': server}
        write_json(path, manifest)
    write_json(plugin / 'managed_runtime.json', {'python': str(python)})
    write_json(market / '.claude-plugin' / 'marketplace.json', {
        'name': MARKETPLACE, 'owner': {'name': 'saygo'},
        'plugins': [{'name': NAME, 'source': './plugins/' + NAME,
                     'description': 'Managed Saygo runtime and visual operation skill'}]})
    write_json(market / '.agents' / 'plugins' / 'marketplace.json', {
        'name': MARKETPLACE, 'interface': {'displayName': 'Saygo Managed'},
        'plugins': [{'name': NAME, 'source': {'source': 'local', 'path': './plugins/' + NAME},
                     'policy': {'installation': 'AVAILABLE', 'authentication': 'ON_INSTALL'},
                     'category': 'Productivity'}]})
    return market


def install_client(client, market):
    if client == 'agy':
        configure_agy(market, uninstall=False, invoke_cli=True)
        return
    if client in ('qoder', 'qodercn'):
        configure_client(client, market)
        return
    run([client, 'plugin', 'marketplace', 'add', market])
    command = 'add' if client == 'codex' else 'install'
    run([client, 'plugin', command, NAME + '@' + MARKETPLACE])
    if client == 'codex':
        configure_client(client, market)
    if client == 'claude':
        # install is a no-op for an existing plugin; update refreshes its cache.
        run([client, 'plugin', 'update', NAME + '@' + MARKETPLACE])
        configure_client(client, market)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client', choices=['codex', 'claude', 'agy', 'antigravity', 'qoder', 'qodercn', 'both', 'all', 'auto'], default='auto',
                        help='auto detects installed clients; both = Claude+Codex; all = all five (antigravity aliases agy)')
    parser.add_argument('--source', help='Explicit source checkout (development only)')
    parser.add_argument('--package-python', help=argparse.SUPPRESS)
    parser.add_argument('--archive', help='Local source ZIP, checked against this release installer SHA256')
    parser.add_argument('--root', type=Path, default=None)
    parser.add_argument('--bin-dir', type=Path, help='Directory for managed saygo CLI launchers')
    parser.add_argument('--no-modify-path', action='store_true', help='Do not add the managed CLI directory to user PATH profiles')
    parser.add_argument('--mobile', action='store_true', help='Also install mobile Python dependencies')
    parser.add_argument('--install-browser', action='store_true', help='Download Chromium for Playwright')
    parser.add_argument('--prepare-only', action='store_true', help='Build runtime and plugins without changing client configuration')
    parser.add_argument('--browser', choices=['chrome', 'edge', 'none'], default='chrome')
    parser.add_argument('--extension-id', help='Override the packaged development/store extension ID')
    parser.add_argument('--bridge-directory', help='Override native host directory (WSL path on WSL)')
    parser.add_argument('--config-file', type=Path, help='Reference an existing user .env file; never copy its secrets into the plugin')
    parser.add_argument('--uninstall', action='store_true', help='Remove plugin and bridge registration; preserve sessions and files')
    parser.add_argument('--auto-update', action=argparse.BooleanOptionalAction, default=None,
                        help='Automatically update compatible runtimes at the next idle client startup')
    parser.add_argument('--update-channel', choices=['stable', 'beta'], default=None)
    args = parser.parse_args(argv)
    local_source = not RELEASE and (Path(__file__).resolve().parents[1]/'pyproject.toml').is_file()
    if not args.uninstall and not args.package_python and (args.source or (local_source and not args.archive)):
        parser.error('Source checkouts cannot replace a user installation. '
                     'Use scripts/install_development.py for project-local development.')
    if args.extension_id and not re.fullmatch('[a-p]{32}', args.extension_id):
        parser.error('--extension-id must contain exactly 32 letters a-p')
    if sys.version_info < (3, 10):
        parser.error('Python 3.10+ is required')
    if args.source and args.archive:
        parser.error('--source and --archive are mutually exclusive')
    if args.config_file:
        args.config_file = args.config_file.expanduser().resolve()
        if not args.config_file.is_file():
            parser.error('--config-file must point to an existing file')
    if args.root is None:
        args.root = default_root()
    if args.uninstall:
        return uninstall(args.root.expanduser().resolve())
    selected_client = 'agy' if args.client == 'antigravity' else args.client
    candidates = ('codex', 'claude', 'agy', 'qoder', 'qodercn')
    clients = ([c for c in candidates if client_available(c)] if selected_client == 'auto'
               else list(candidates) if selected_client == 'all'
               else ['codex', 'claude'] if selected_client == 'both' else [selected_client])
    if not clients and not args.prepare_only:
        parser.error('No supported client detected; select --client explicitly or use --prepare-only')
    if not args.prepare_only:
        for client in clients:
            if client in ('claude', 'codex') and not shutil.which(client):
                parser.error(f'{client} CLI is not installed or not on PATH')
    extras = ['mcp']
    if args.install_browser:
        extras.append('browser')
    if sys.platform == 'win32':
        extras.append('windows')
    elif sys.platform == 'darwin':
        extras.append('mac')
    if args.mobile:
        extras.append('mobile')
    root = args.root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    # Cross-process lock avoids concurrent pip writers; kernel releases it on exit.
    with (root / 'install.lock').open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt
            lock.write(b'0'); lock.flush(); lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        previous = json.loads((root / 'installation.json').read_text()) if (root / 'installation.json').exists() else {}
        config_file = args.config_file or previous.get('config_file')
        if args.prepare_only and previous and not previous.get('prepared_only'):
            raise ValueError('--prepare-only requires a separate root from an installed plugin')
        with tempfile.TemporaryDirectory(prefix='saygo-install-') as temporary:
            source = source_root(args.source, Path(temporary), args.archive)
            extra_string = ','.join(extras)
            use_package_python = False
            if args.package_python:
                candidate_python = Path(args.package_python).expanduser().absolute()
                package_info = inspect_package_python(candidate_python, source, root, extras)
                if package_info['in_venv'] and not package_info['is_managed']:
                    use_package_python = True
                    python = candidate_python
                    if not package_info['extras_satisfied']:
                        run([python, '-m', 'pip', 'install', '--disable-pip-version-check',
                             f"saygo-agent-control[{extra_string}]=={package_info['version']}"])
                else:
                    if not package_info['in_venv']:
                        print('Global Python environment detected; preparing an isolated Saygo runtime '
                              'instead of modifying or binding global packages.', flush=True)
                    python = prepare_runtime(source, root, extra_string)
            else:
                python = prepare_runtime(source, root, extra_string)
            if args.install_browser:
                run([python, '-m', 'playwright', 'install', 'chromium'])
            market = prepare_plugin(source, root, python, fingerprint(source, extra_string), config_file)
            release = json.loads((source / 'distribution/release.json').read_text())
            extension_id = args.extension_id or previous.get('extension_id') or release['store_extension_id']
            bridge = previous.get('bridge') if not args.prepare_only else None
            record = {'python': str(python), 'marketplace': str(market),
                      'clients': previous.get('clients', []) if not args.prepare_only else [],
                      'prepared_only': args.prepare_only, 'bridge': bridge,
                      'version': release['version'], 'extension_id': extension_id,
                      'config_file': str(config_file) if config_file else None,
                      'mobile': args.mobile, 'install_browser': args.install_browser}
            record['runtime_mode'] = 'package' if use_package_python else 'managed'
            if not use_package_python and not args.prepare_only:
                for preserved in ('cli_shims', 'bin_dir', 'added_user_path', 'path_profile', 'path_line'):
                    if preserved in previous:
                        record[preserved] = previous[preserved]
            record['browser'] = args.browser
            spec = importlib.util.spec_from_file_location('saygo_update_metadata', source/'saygo/updates.py')
            updater = importlib.util.module_from_spec(spec); spec.loader.exec_module(updater)
            record['compatibility'] = updater.compatibility(source)
            if not args.prepare_only:
                if record['runtime_mode'] == 'managed':
                    record.update(install_cli_shims(root, python, bin_dir=args.bin_dir,
                                                    modify_path=not args.no_modify_path))
                elif previous.get('cli_shims'):
                    uninstall_cli_shims(root, previous)
                    (root / 'active-python.txt').unlink(missing_ok=True)
                if args.browser != 'none':
                    command = [str(python), '-I', '-m', 'saygo.integrations.browser_setup',
                               '--extension-id', extension_id, '--browser', args.browser, '--save-default']
                    if args.bridge_directory:
                        command += ['--directory', args.bridge_directory]
                    bridge = json.loads(subprocess.check_output(command, text=True))
                    record['bridge'] = bridge
                # Keep recovery metadata even when a client CLI fails partway through.
                write_json(root / 'installation.json', record)
                for client in clients:
                    if client not in record['clients']:
                        record['clients'].append(client)
                    write_json(root / 'installation.json', record)
                    install_client(client, market)
            extension = Path(bridge['directory']) / 'extension' if bridge else root / 'browser-extension'
            shutil.copytree(source / 'extensions/saygo-browser', extension, dirs_exist_ok=True)
            write_json(root / 'installation.json', record)
            (root/'active-runtime.json').unlink(missing_ok=True)
            (root/'pending-runtime.json').unlink(missing_ok=True)
            (root/'update-state.json').unlink(missing_ok=True)
            updates = json.loads((root/'updates.json').read_text()) if (root/'updates.json').exists() else {'automatic': False, 'channel': 'stable'}
            if args.auto_update is not None: updates['automatic'] = args.auto_update
            if args.update_channel: updates['channel'] = args.update_channel
            write_json(root/'updates.json', updates)
            print(f'Prepared plugin: {market / "plugins" / NAME}')
            if not args.prepare_only:
                print('Installed. Start a new client session and ask Saygo to operate a test application.')
                if args.browser != 'none':
                    if extension_id != release['development_extension_id']:
                        print('Install the extension from: https://chromewebstore.google.com/detail/' + extension_id)
                    else:
                        if bridge.get('host') == 'windows':
                            extension = subprocess.check_output(['wslpath', '-w', str(extension)], text=True).strip()
                        print(f'Open {args.browser}://extensions, enable Developer mode, Load unpacked: {extension}')
                    print('Then open Saygo Browser and click Connect. Browser confirmation is required.')


def uninstall(root):
    record = json.loads((root / 'installation.json').read_text())
    if record.get('uninstalled'):
        print('Already uninstalled. Files preserved at ' + str(root))
        return
    if record.get('prepared_only'):
        print('Prepared only: no registrations to remove. Files preserved at ' + str(root))
        return
    for client in list(record['clients']):
        if client == 'agy':
            configure_agy(record['marketplace'], uninstall=True, invoke_cli=True)
        else:
            if client in ('codex', 'claude'):
                command = 'remove' if client == 'codex' else 'uninstall'
                run([client, 'plugin', command, NAME + '@' + MARKETPLACE])
            unconfigure_client(client, record['marketplace'])
        record['clients'].remove(client)
        write_json(root / 'installation.json', record)
    if record.get('bridge'):
        run(record['bridge']['uninstall_command'])
        default = Path(os.environ.get('SAYGO_HOME_DIR', Path.home()/'.saygo')) / 'browser-bridge.json'
        if default.exists() and json.loads(default.read_text()).get('directory') == record['bridge']['directory']:
            default.unlink()
    uninstall_cli_shims(root, record)
    for key in ('cli_shims', 'added_user_path', 'path_profile', 'path_line'):
        record.pop(key, None)
    record['uninstalled'] = True
    write_json(root / 'installation.json', record)
    print('Registrations removed. Sessions, runtimes and extension files preserved. Remove the extension in your browser.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f'Saygo installation failed: {exc}', file=sys.stderr)
        sys.exit(1)
