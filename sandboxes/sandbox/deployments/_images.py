"""Independent deployment images, including the separate documentation toolchain."""

import modal

PACKAGES = ("modal>=1.6.4", "fastapi>=0.100.0", "pydantic>=2.0.0", "httpx>=0.27.0",
            "python-dotenv>=1.0.0", "qrcode>=7.4.2", "PyYAML>=6.0.2")
DOCS_DEPLOY_APT_PACKAGES = ("git", "openssh-client", "curl", "ca-certificates", "gnupg")
DOCS_DEPLOY_PIP_PACKAGES = (*PACKAGES, "zensical>=0.1.1")
DOCS_DEPLOY_RUN_COMMANDS = (
    "curl -fsSL https://deb.nodesource.com/setup_24.x | bash -",
    "apt-get install -y nodejs", "npm install -g wrangler",
)
base = modal.Image.debian_slim().apt_install("git", "openssh-client", "curl", "ca-certificates").pip_install(*PACKAGES)
image = base.add_local_python_source("sandbox", "shared")
docs_deploy_image = (modal.Image.debian_slim().apt_install(*DOCS_DEPLOY_APT_PACKAGES)
    .run_commands(*DOCS_DEPLOY_RUN_COMMANDS).pip_install(*DOCS_DEPLOY_PIP_PACKAGES)
    .add_local_python_source("sandbox", "shared"))
