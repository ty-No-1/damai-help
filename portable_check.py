"""Offline runtime smoke checks; no purchases, device installation or clicks."""
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent
result = {'python': sys.executable, 'checks': {}}
for name in ['appium', 'selenium', 'ntplib', 'requests', 'PIL', 'rapidocr_onnxruntime', 'calibrate', 'rehearsal']:
    importlib.import_module(name)
    result['checks'][name] = 'OK'
for name, args in [('node', ['node', '--version']), ('java', ['java', '-version']), ('adb', ['adb', 'version'])]:
    proc = subprocess.run(args, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
    if proc.returncode:
        raise RuntimeError(name + ': ' + proc.stderr)
    result['checks'][name] = (proc.stdout + proc.stderr).splitlines()[0]
from rapidocr_onnxruntime import RapidOCR
RapidOCR()
result['checks']['ocr_models'] = 'OK'
manifest = root / 'runtime' / 'appium' / 'node_modules' / '.cache' / 'appium' / 'extensions.yaml'
result['checks']['driver_path'] = json.loads(manifest.read_text())['drivers']['uiautomator2']['installPath']
(root / 'logs').mkdir(exist_ok=True)
(root / 'logs' / 'runtime-check.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(result, ensure_ascii=False, indent=2))
