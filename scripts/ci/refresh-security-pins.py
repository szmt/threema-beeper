#!/usr/bin/env python3
"""Refresh exact security pins on CI using registry-verified dependency metadata."""
import difflib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import yaml

root = Path(__file__).resolve().parents[2]
def digest(data):
    return hashlib.sha256(data).hexdigest()
def run(args, cwd, **kwargs):
    return subprocess.run(args, cwd=cwd, check=True, **kwargs)

package = root / 'package.json'
text = package.read_text()
assert text.count('"tar": "7.5.21"') == 1
package.write_text(text.replace('"tar": "7.5.21"', '"tar": "8.0.2"'))
workspace = root / '.local/sources/threema-desktop/pnpm-workspace.yaml'
config = yaml.safe_load(workspace.read_text())
assert isinstance(config, dict)
overrides = config.setdefault('overrides', {})
assert isinstance(overrides, dict)
overrides['tar'] = '8.0.2'
workspace.write_text(yaml.safe_dump(config, sort_keys=False, allow_unicode=True))

pins_path = root / 'native/bbctl/dependencies.json'
patch_path = root / 'native/bbctl/dependencies.patch'
pins = json.loads(pins_path.read_text())
old_patch = patch_path.read_bytes()
assert digest(old_patch) == pins['patchSha256']
source = root / '.local/sources/bridge-manager'
env = dict(os.environ, GOTOOLCHAIN='local', GOWORK='off', CGO_ENABLED='0', GOSUMDB='sum.golang.org', GOPROXY='https://proxy.golang.org', GONOSUMDB='', GOPRIVATE='')
with tempfile.TemporaryDirectory() as tmp:
    build = Path(tmp)
    archive = subprocess.check_output(['git', 'archive', '621b50c3c9e395eda28ebe522a1406fdef71c8c9'], cwd=source)
    run(['tar', '-xf', '-'], build, input=archive)
    originals = {name: (build / name).read_bytes() for name in ('go.mod', 'go.sum')}
    for name, data in originals.items():
        assert digest(data) == pins['originalFiles'][name]
    run(['patch', '-p1', '--batch', '--fuzz=0'], build, input=old_patch)
    for name in originals:
        assert digest((build / name).read_bytes()) == pins['patchedFiles'][name]
    run(['go', 'get', 'golang.org/x/net@v0.62.0'], build, env=env)
    run(['go', 'mod', 'download'], build, env=env)
    run(['go', 'mod', 'verify'], build, env=env)
    for module in pins['modules']:
        pins['modules'][module] = subprocess.check_output(['go', 'list', '-mod=readonly', '-m', '-f', '{{.Version}}', module], cwd=build, env=env, text=True).strip()
    assert pins['modules']['golang.org/x/net'] == 'v0.62.0'
    patch = ''
    for name, original in originals.items():
        updated = (build / name).read_bytes()
        pins['patchedFiles'][name] = digest(updated)
        patch += ''.join(difflib.unified_diff(original.decode().splitlines(True), updated.decode().splitlines(True), 'a/'+name, 'b/'+name))
    patch_path.write_text(patch)
    pins['patchSha256'] = digest(patch_path.read_bytes())
    pins_path.write_text(json.dumps(pins, indent=2) + '\n')
