"""T3 Code container setup utilities.

Starting T3 Serve never mints a Pairing URL. Pairing URLs are created only when the
operator asks for one (the dashboard dialog).
"""

from __future__ import annotations

import json
import logging

import modal

logger = logging.getLogger(__name__)


def configure_t3(
    sandbox: modal.Sandbox,
    t3_url: str,
    ssh_host: str,
) -> None:
    """Configures the T3 Code runtime's public URL and SSH host, without creating access."""
    clean_url = t3_url.rstrip("/")
    try:
        cfg = (
            f"import json, os, time\nurl = {json.dumps(clean_url)}\nhost = {json.dumps(ssh_host)}\n"
            "os.makedirs('/root/.t3', exist_ok=True)\n"
            "open('/root/.t3/public_url', 'w').write(url + '\\n')\n"
            "try:\n open('/etc/machine-info', 'w').write(f'PRETTY_HOSTNAME=\"{host}\"\\n')\n"
            "except Exception: pass\n"
            "for p in ['/etc/environment', '/root/.bashrc']:\n"
            " try:\n"
            "  c = open(p).read() if os.path.exists(p) else ''\n"
            "  with open(p, 'a+') as f:\n"
            "   if 'T3_PUBLIC_URL=' not in c: f.write(f'export T3_PUBLIC_URL=\"{url}\"\\n')\n"
            "   if 'T3_SSH_HOST=' not in c: f.write(f'export T3_SSH_HOST=\"{host}\"\\n')\n"
            " except Exception: pass\n"
            "rt = '/root/.t3/userdata/server-runtime.json'\n"
            "for _ in range(20):\n"
            " if os.path.isfile(rt):\n"
            "  try:\n"
            "   d = json.load(open(rt))\n"
            "   if d.get('devUrl') != url:\n"
            "    d['devUrl'] = url\n"
            "    json.dump(d, open(rt + '.tmp', 'w'), indent=2)\n"
            "    os.replace(rt + '.tmp', rt)\n"
            "   break\n"
            "  except Exception: pass\n"
            " time.sleep(0.25)\n"
        )
        sandbox.exec("python3", "-c", cfg).wait()
    except Exception as exc:
        logger.debug("Failed configuring T3 runtime state: %s", exc)
