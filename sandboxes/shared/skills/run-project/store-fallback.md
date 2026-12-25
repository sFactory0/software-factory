# Project Store fallback

Use this at step 2 of [run-project](SKILL.md#2-require-a-factory-project-and-detect-auth) only when `modal-sandbox projects detect` is unavailable. It reads the same Project Store from Python, keeping tokens out of process arguments.

```bash
SF_OWNER="<owner>" SF_REPO="<repo>" python3 -c "
import os
from sandbox.env_store import resolve_gh_token
from sandbox.projects._manifest import ProjectManifestStore
from sandbox.projects._remote_store import open_project_record_store
token = resolve_gh_token()
if not token:
    raise SystemExit('Missing GitHub token')
store = ProjectManifestStore(open_project_record_store())
stored, manifest = store.read(os.environ['SF_REPO'])
print('connected' if stored else 'unconnected')
print('auth' if manifest and 'auth' in manifest.features else 'no-auth')
"
```
