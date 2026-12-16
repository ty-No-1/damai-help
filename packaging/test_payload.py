"""Validate relocated payload with only bundled runtimes on PATH."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

root = Path(sys.argv[1]).resolve()
spec = importlib.util.spec_from_file_location('portable', root / 'portable_launcher.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
saved_path = os.environ.get('PATH', '')
os.environ['PATH'] = str(Path(os.environ['SystemRoot']) / 'System32') + os.pathsep + os.environ['SystemRoot']
env = module.prepare_environment(root)
os.environ['PATH'] = saved_path
env['APPIUM_HOME'] = str(root / 'runtime' / 'appium')
flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
runtime = root / 'runtime'
logs = root / 'logs'
logs.mkdir(exist_ok=True)
results = {'root': str(root), 'system_runtime_path_removed': True}
python = runtime / 'python' / 'python.exe'
subprocess.run([str(python), '-X', 'utf8', str(root / 'portable_check.py')], env=env, cwd=root, check=True, creationflags=flags)
results['runtime_check'] = json.loads((logs / 'runtime-check.json').read_text(encoding='utf-8'))

def wait_json(url, process):
    for _ in range(45):
        if process.poll() is not None: raise RuntimeError('Server exited: ' + str(process.returncode))
        try:
            # The console can spend two seconds probing the default Appium port.
            with urllib.request.urlopen(url, timeout=6) as response: return json.load(response)
        except Exception: time.sleep(1)
    raise RuntimeError('Server readiness timed out: ' + url)

with (logs / 'integration-appium.log').open('w', encoding='utf-8') as log:
    appium = subprocess.Popen([str(runtime / 'node' / 'node.exe'), str(runtime / 'appium-server' / 'node_modules' / 'appium' / 'index.js'), '--address', '127.0.0.1', '--port', '14723'], cwd=root, env=env, stdout=log, stderr=log, creationflags=flags)
    try:
        results['appium_status'] = wait_json('http://127.0.0.1:14723/status', appium)
        assert results['appium_status']['value']['ready']
    finally:
        appium.terminate()
        appium.wait(timeout=20)
text = (logs / 'integration-appium.log').read_text(encoding='utf-8')
assert 'uiautomator2@10.8.5' in text, text[-4000:]
assert 'Could not load' not in text, text[-4000:]
results['uiautomator2_loaded'] = True
with (logs / 'integration-console.log').open('w', encoding='utf-8') as log:
    server = subprocess.Popen([str(python), '-X', 'utf8', '-u', '-c', 'import server; server.PORT=18787; server.webbrowser.open=lambda *_:False; server.main()'], cwd=root, env=env, stdout=log, stderr=log, creationflags=flags)
    try:
        results['console_status'] = wait_json('http://127.0.0.1:18787/api/status', server)
        with urllib.request.urlopen('http://127.0.0.1:18787/') as response:
            assert response.status == 200
            results['console_html_bytes'] = len(response.read())
    finally:
        server.terminate()
        server.wait(timeout=20)
verify = subprocess.run([str(runtime / 'java' / 'bin' / 'java.exe'), '-jar', str(runtime / 'android' / 'build-tools' / '36.0.0' / 'lib' / 'apksigner.jar'), 'verify', str(root / '手机组件' / 'uiautomator2-server.apk')], env=env, cwd=root, capture_output=True, timeout=60, creationflags=flags)
assert verify.returncode == 0, verify.stderr.decode(errors='replace')
results['apk_signature_verified_by_bundled_sdk'] = True
(logs / 'integration-result.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
print('PASS: isolated Python/OCR, bundled Appium and driver, console HTTP, APK signature')
