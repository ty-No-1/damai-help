"""Offline Windows distribution launcher; never relies on machine-wide runtimes."""
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.request
import webbrowser


def prepare_environment(root):
    env = os.environ.copy()
    # Windows WinUSB devices may be missing from the default ADB backend.
    env.setdefault("ADB_LIBUSB", "1")
    runtime = root / 'runtime'
    env.update(PYTHONUTF8='1', PYTHONNOUSERSITE='1',
               PYTHONHOME=str(runtime / 'python'), JAVA_HOME=str(runtime / 'java'),
               ANDROID_HOME=str(runtime / 'android'), ANDROID_SDK_ROOT=str(runtime / 'android'),
               APPIUM_HOME=str(runtime / 'appium'))
    env.pop('PYTHONPATH', None)
    paths = [runtime / 'python', runtime / 'node', runtime / 'java' / 'bin',
             runtime / 'android' / 'platform-tools', runtime / 'appium-server' / 'node_modules' / '.bin']
    env['PATH'] = os.pathsep.join(map(str, paths)) + os.pathsep + env.get('PATH', '')
    manifest = runtime / 'appium' / 'node_modules' / '.cache' / 'appium' / 'extensions.yaml'
    data = json.loads((root / 'driver-manifest.json').read_text(encoding='utf-8'))
    data['drivers']['uiautomator2']['installPath'] = str(runtime / 'appium' / 'node_modules' / 'appium-uiautomator2-driver')
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(data, indent=2), encoding='utf-8')
    return env


def main():
    root = Path(sys.executable if getattr(sys, 'frozen', False) else __file__).resolve().parent
    env = prepare_environment(root)
    mode = sys.argv[1] if len(sys.argv) > 1 else '--start'
    python = str(root / 'runtime' / 'python' / 'python.exe')
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    if mode == '--check':
        return subprocess.call([python, '-X', 'utf8', str(root / 'portable_check.py')], cwd=root, env=env)
    if mode == '--install-phone':
        return subprocess.call([python, '-X', 'utf8', str(root / 'install_phone_apks.py')], cwd=root, env=env)
    if mode == '--stop':
        subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(root / 'stop-portable.ps1')], env=env, check=True)
        return 0
    logs = root / 'logs'
    logs.mkdir(exist_ok=True)
    env['DAMAI_PORTABLE'] = '1'
    try:
        port = int((logs / 'console.port').read_text(encoding='ascii'))
        pid = int((logs / 'console.pid').read_text(encoding='ascii'))
        url = f'http://127.0.0.1:{port}/'
        with urllib.request.urlopen(url + 'api/status', timeout=4) as response:
            if json.load(response).get('console_pid') == pid:
                if not env.get('DAMAI_NO_BROWSER'):
                    webbrowser.open(url)
                return 0
    except (OSError, ValueError):
        pass
    try:
        with urllib.request.urlopen('http://127.0.0.1:4723/status', timeout=2) as r:
            appium_ready = r.status == 200
    except Exception:
        appium_ready = False
    if not appium_ready:
        node = root / 'runtime' / 'node' / 'node.exe'
        entry = root / 'runtime' / 'appium-server' / 'node_modules' / 'appium' / 'index.js'
        with (logs / 'appium.log').open('a', encoding='utf-8') as log:
            proc = subprocess.Popen([str(node), str(entry), '--address', '127.0.0.1', '--port', '4723'],
                                    cwd=root, env=env, stdout=log, stderr=log, creationflags=flags)
        (logs / 'appium.pid').write_text(str(proc.pid), encoding='ascii')
    with (logs / 'console.log').open('a', encoding='utf-8') as log:
        proc = subprocess.Popen([python, '-X', 'utf8', '-u', str(root / 'server.py')],
                                cwd=root, env=env, stdout=log, stderr=log, creationflags=flags)
    (logs / 'console.pid').write_text(str(proc.pid), encoding='ascii')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, str(exc), 'Damai Helper', 0x10)
        sys.exit(1)
