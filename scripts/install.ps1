# Install Saygo in an isolated managed virtual environment on Windows.
# Usage:
#   & ([scriptblock]::Create((irm https://saygo.work/install.ps1))) --client codex
#   irm https://saygo.work/install.ps1 | iex
$ErrorActionPreference = 'Stop'
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.ServicePointManager]::SecurityProtocol
} catch {
}

function Test-SaygoPython {
    param(
        [Parameter(Mandatory = $true)][string]$Command,
        [string[]]$PrefixArgs = @()
    )
    try {
        $probe = 'import sys, venv; sys.stdout.write(sys.executable if sys.version_info >= (3, 10) else ""); raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'
        $output = & $Command @PrefixArgs -I -c $probe 2>$null
        if ($LASTEXITCODE -eq 0 -and $output) {
            $exe = ($output | Out-String).Trim()
            if ($exe -and (Test-Path -LiteralPath $exe)) {
                return $exe
            }
        }
    } catch {
    }
    return $null
}

function Find-SaygoPython {
    if ($env:SAYGO_PYTHON) {
        $found = Test-SaygoPython -Command $env:SAYGO_PYTHON
        if ($found) { return $found }
        throw "Saygo installation failed: SAYGO_PYTHON ($($env:SAYGO_PYTHON)) must be Python 3.10+ with venv support."
    }
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $found = Test-SaygoPython -Command 'py' -PrefixArgs @('-3')
        if ($found) { return $found }
    }
    foreach ($name in @('python', 'python3')) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source) {
            $found = Test-SaygoPython -Command $cmd.Source
            if ($found) { return $found }
        }
    }
    $roots = @()
    if ($env:LOCALAPPDATA) { $roots += (Join-Path $env:LOCALAPPDATA 'Programs\Python') }
    if ($env:ProgramFiles) { $roots += $env:ProgramFiles }
    foreach ($base in $roots) {
        if (Test-Path -LiteralPath $base) {
            $dirs = Get-ChildItem -LiteralPath $base -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue |
                Sort-Object Name -Descending
            foreach ($dir in $dirs) {
                $candidate = Join-Path $dir.FullName 'python.exe'
                if (Test-Path -LiteralPath $candidate) {
                    $found = Test-SaygoPython -Command $candidate
                    if ($found) { return $found }
                }
            }
        }
    }
    throw 'Saygo installation failed: Python 3.10+ is required. Install Python from https://www.python.org/downloads/windows/ or run: winget install -e --id Python.Python.3.12'
}

$saygoBootstrapSource = @'
#!/usr/bin/env python3
"""Download and run the latest checksum-verified Saygo release installer.

Requires Python 3.10+. No Git, pip package or manually downloaded release needed.
Remaining arguments are passed to the versioned installer.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request

REPOSITORY = 'WilliamSkyWalker/saygo'
API = 'https://api.github.com/repos/' + REPOSITORY + '/releases?per_page=100'


def fetch(url):
    request = urllib.request.Request(url, headers={'User-Agent': 'Saygo-Installer'})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def latest(channel='beta'):
    candidates = []
    for release in json.loads(fetch(API)):
        tag = release.get('tag_name', '')
        if release.get('draft') or (channel == 'stable' and release.get('prerelease')):
            continue
        if re.fullmatch(r'v\d+\.\d+\.\d+', tag):
            candidates.append(release)
    if not candidates:
        raise ValueError('No releases available for '+channel+'; use --channel beta for prereleases')
    return max(candidates, key=lambda item: tuple(map(int, item['tag_name'][1:].split('.'))))


def _default_root():
    override = os.environ.get('SAYGO_INSTALL_ROOT')
    return Path(override).expanduser() if override else Path.home() / '.local/share/saygo/agent-plugin'


def _default_bin_dir():
    if os.environ.get('SAYGO_BIN_DIR'):
        return Path(os.environ['SAYGO_BIN_DIR']).expanduser().resolve()
    if os.name == 'nt':
        local = Path(os.environ['LOCALAPPDATA']) if os.environ.get('LOCALAPPDATA') else (Path.home() / 'AppData/Local')
        return (local / 'Saygo/bin').resolve()
    return (Path.home() / '.local/bin').resolve()


def _write_atomic(path, text, executable=False, newline='\n'):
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


def _sh_quote(value):
    return "'" + str(value).replace("'", "'\"'\"'") + "'"


def _posix_shim(root, python, module):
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


def _windows_cmd_shim(root, python, module):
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


def _can_write_shim(path, owner):
    if path.is_symlink():
        return not path.exists()
    if not path.exists():
        return True
    try:
        text = path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return False
    return 'Managed by Saygo installer' in text and f'Saygo-Owner: {owner}' in text


def _configure_path(bin_dir, modify_path):
    bin_dir = Path(bin_dir).resolve()
    metadata = {'bin_dir': str(bin_dir)}
    entries = [p for p in os.environ.get('PATH', '').split(os.pathsep) if p.strip()]
    if os.name == 'nt':
        norm = lambda v: os.path.normcase(str(v).strip().rstrip('\\/'))
        in_current = any(norm(item) == norm(bin_dir) for item in entries)
    else:
        in_current = any(Path(item).expanduser().resolve() == bin_dir for item in entries if Path(item).expanduser().exists() or item.rstrip('/') == str(bin_dir).rstrip('/'))
    if not in_current:
        os.environ['PATH'] = str(bin_dir) + (os.pathsep + os.environ['PATH'] if os.environ.get('PATH') else '')
    if not modify_path:
        return metadata
    if os.name == 'nt':
        import winreg
        target = str(bin_dir)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment', 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
            try:
                current, kind = winreg.QueryValueEx(key, 'Path')
            except FileNotFoundError:
                current, kind = '', winreg.REG_EXPAND_SZ
            items = [item for item in current.split(';') if item.strip()]
            norm = lambda v: os.path.normcase(str(v).strip().rstrip('\\/'))
            if not any(norm(item) == norm(target) for item in items):
                updated = ';'.join([*items, target]) if items else target
                winreg.SetValueEx(key, 'Path', 0,
                                  kind if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) else winreg.REG_EXPAND_SZ,
                                  updated)
                metadata['added_user_path'] = target
        try:
            import ctypes
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, 'Environment', 0x0002, 1000, None)
        except Exception:
            pass
        return metadata
    home = Path.home()
    shell = Path(os.environ.get('SHELL', '')).name
    if shell == 'zsh' or (sys.platform == 'darwin' and not shell):
        profile = home / '.zshrc'
    elif shell == 'bash':
        profile = (home / '.bash_profile') if (sys.platform == 'darwin' and (home / '.bash_profile').exists() and not (home / '.bashrc').exists()) else (home / '.bashrc')
    else:
        profile = home / '.profile'
    existing = profile.read_text(encoding='utf-8', errors='replace') if profile.is_file() else ''
    home_local = (home / '.local/bin').resolve()
    expr = '$HOME/.local/bin' if bin_dir == home_local else str(bin_dir).replace('\\', '\\\\').replace('"', '\\"').replace('$', '\\$').replace('`', '\\`')
    line = f'export PATH="{expr}:$PATH" # Managed by Saygo installer\n'
    markers = [str(bin_dir), line.strip()]
    if bin_dir == home_local:
        markers.extend(['$HOME/.local/bin', '${HOME}/.local/bin', '~/.local/bin'])
    if not any(marker in existing for marker in markers):
        prefix = '\n' if existing and not existing.endswith('\n') else ''
        _write_atomic(profile, existing + prefix + line)
        metadata['path_profile'] = str(profile)
        metadata['path_line'] = line
    if not in_current:
        print(f'Added {bin_dir} to {profile.name}. For this shell, run: export PATH="{expr}:$PATH"', flush=True)
    return metadata


def ensure_managed_cli(number, root=None, bin_dir=None, modify_path=True):
    """Backfill CLI launchers when bootstrapping an older release installer."""
    target_root = Path(root).expanduser().resolve() if root else _default_root().expanduser().resolve()
    record_path = target_root / 'installation.json'
    if not record_path.is_file():
        return
    record = json.loads(record_path.read_text(encoding='utf-8'))
    if (record.get('version') != number
            or record.get('runtime_mode', 'managed') != 'managed'
            or record.get('prepared_only')
            or record.get('uninstalled')
            or record.get('cli_shims')):
        return
    python = record.get('python')
    if not python or not Path(python).is_file():
        return
    owner = str(target_root)
    _write_atomic(target_root / 'active-python.txt', f'{python}\n')
    explicit_bin = bin_dir or os.environ.get('SAYGO_BIN_DIR')
    if explicit_bin:
        target_bin = Path(explicit_bin).expanduser().resolve()
    elif target_root == _default_root().expanduser().resolve():
        target_bin = _default_bin_dir()
    else:
        target_bin = (target_root / 'bin').resolve()
        modify_path = False
    target_bin.mkdir(parents=True, exist_ok=True)
    shims = []
    for name, module in (('saygo', 'saygo.cli'), ('saygo-mcp', 'saygo.mcp.server')):
        candidates = [(target_bin / name, _posix_shim(target_root, python, module), True, '\n')]
        if os.name == 'nt':
            candidates.insert(0, (target_bin / f'{name}.cmd', _windows_cmd_shim(target_root, python, module), False, ''))
        for shim_path, content, executable, newline in candidates:
            if not _can_write_shim(shim_path, owner):
                print(f'Warning: leaving existing unmanaged command unchanged: {shim_path}', file=sys.stderr)
                continue
            if shim_path.is_symlink():
                shim_path.unlink(missing_ok=True)
            _write_atomic(shim_path, content, executable=executable, newline=newline)
            shims.append(str(shim_path))
    record['cli_shims'] = shims
    record['bin_dir'] = str(target_bin)
    if shims:
        record.update(_configure_path(target_bin, modify_path))
        resolved = shutil.which('saygo')
        if resolved:
            try:
                if Path(resolved).resolve().parent != target_bin:
                    print(f'Warning: {resolved} precedes {target_bin} on PATH; remove the older global saygo binary or place {target_bin} earlier in PATH.',
                          file=sys.stderr)
            except OSError:
                pass
    _write_atomic(record_path, json.dumps(record, ensure_ascii=False, indent=2) + '\n')


def _extract_local_options(options, supports_cli_flags):
    forwarded = []
    root = None
    bin_dir = None
    no_modify_path = False
    index = 0
    while index < len(options):
        item = options[index]
        if item == '--root' and index + 1 < len(options):
            root = options[index + 1]
            forwarded.extend([item, root])
            index += 2
            continue
        if item.startswith('--root='):
            root = item.split('=', 1)[1]
            forwarded.append(item)
            index += 1
            continue
        if item == '--bin-dir' and index + 1 < len(options):
            bin_dir = options[index + 1]
            if supports_cli_flags:
                forwarded.extend([item, bin_dir])
            index += 2
            continue
        if item.startswith('--bin-dir='):
            bin_dir = item.split('=', 1)[1]
            if supports_cli_flags:
                forwarded.append(item)
            index += 1
            continue
        if item == '--no-modify-path':
            no_modify_path = True
            if supports_cli_flags:
                forwarded.append(item)
            index += 1
            continue
        forwarded.append(item)
        index += 1
    return forwarded, root, bin_dir, no_modify_path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--channel', choices=['stable', 'beta'], default='beta',
                        help='beta includes prereleases (default during the Saygo beta)')
    parser.add_argument('--check', action='store_true', help='Show the latest version without installing')
    args, options = parser.parse_known_args(argv)
    if sys.version_info < (3, 10): parser.error('Python 3.10+ is required')
    release = latest(args.channel)
    number = release['tag_name'][1:]
    name = 'install-saygo-'+number+'.py'
    url = 'https://github.com/'+REPOSITORY+'/releases/download/'+release['tag_name']+'/'+name
    asset = next((item for item in release.get('assets', []) if item['name'] == name), None)
    if not asset or asset.get('browser_download_url') != url:
        raise ValueError('Latest release is missing its versioned installer')
    print('Latest Saygo: '+number+' ('+args.channel+')', flush=True)
    if args.check: return 0
    digest = asset.get('digest', '')
    if not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
        raise ValueError('Installer asset has no SHA256 digest')
    data = fetch(url)
    if hashlib.sha256(data).hexdigest() != digest[7:]:
        raise ValueError('Installer SHA256 mismatch; installation cancelled')
    forwarded, root, bin_dir, no_modify_path = _extract_local_options(options, b'--bin-dir' in data)
    with tempfile.TemporaryDirectory(prefix='saygo-bootstrap-') as temporary:
        installer = Path(temporary)/name; installer.write_bytes(data)
        if not any(item == '--update-channel' or item.startswith('--update-channel=') for item in forwarded):
            forwarded += ['--update-channel', args.channel]
        rc = subprocess.call([sys.executable, str(installer), *forwarded])
    if rc == 0 and '--uninstall' not in options and '--prepare-only' not in options:
        ensure_managed_cli(number, root=root, bin_dir=bin_dir, modify_path=not no_modify_path)
    return rc


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as exc:
        print('Saygo installation failed: '+str(exc), file=sys.stderr)
        raise SystemExit(1)
'@

$saygoArgs = @($args)
$hasChannel = $false
$hasClient = $false
foreach ($item in $saygoArgs) {
    if ($item -eq '--channel' -or $item -like '--channel=*') { $hasChannel = $true }
    if ($item -eq '--client' -or $item -like '--client=*') { $hasClient = $true }
}
if (-not $hasClient -and $env:SAYGO_CLIENT) {
    $saygoArgs = @('--client', $env:SAYGO_CLIENT) + $saygoArgs
}
if (-not $hasChannel) {
    $saygoArgs = @('--channel', 'stable') + $saygoArgs
}

$pythonExe = Find-SaygoPython
$tempScript = $null
try {
    if ($env:SAYGO_BOOTSTRAP_SCRIPT) {
        $scriptPath = $env:SAYGO_BOOTSTRAP_SCRIPT
    } else {
        $tempScript = Join-Path ([System.IO.Path]::GetTempPath()) ("saygo-bootstrap-" + [System.Guid]::NewGuid().ToString('N') + ".py")
        [System.IO.File]::WriteAllText($tempScript, $saygoBootstrapSource, (New-Object System.Text.UTF8Encoding($false)))
        $scriptPath = $tempScript
    }
    & $pythonExe $scriptPath @saygoArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Saygo installer exited with code $LASTEXITCODE."
    }
} finally {
    if ($tempScript -and (Test-Path -LiteralPath $tempScript)) {
        Remove-Item -LiteralPath $tempScript -Force -ErrorAction SilentlyContinue
    }
}

$binDir = if ($env:SAYGO_BIN_DIR) {
    $env:SAYGO_BIN_DIR
} elseif ($env:LOCALAPPDATA) {
    Join-Path $env:LOCALAPPDATA 'Saygo\bin'
} else {
    Join-Path $HOME 'AppData\Local\Saygo\bin'
}
if (Test-Path -LiteralPath $binDir) {
    $normalized = $binDir.TrimEnd('\', '/')
    $currentEntries = ($env:Path -split ';') | Where-Object { $_ }
    $present = $false
    foreach ($entry in $currentEntries) {
        if ($entry.Trim().TrimEnd('\', '/').Equals($normalized, [System.StringComparison]::OrdinalIgnoreCase)) {
            $present = $true
            break
        }
    }
    if (-not $present) {
        $env:Path = "$binDir;$env:Path"
    }
}
