"""Official Release Channel for consumer deployments (ADR 0218).

Maintainers publish versioned release manifests and anonymously pullable GHCR stack images plus the
Docker Hub environment images. A consumer host deploys and updates from verified manifest digests and the
checksummed source archive without a GitHub token, organization name, private registry credential, or
GitHub App for deployment.
"""

from sandbox.stack_images import CORE_DEPLOYMENT_IMAGES, CORE_FACTORY_IMAGES

from ._channel import (
    DEFAULT_MANIFEST_URL,
    OFFICIAL_OWNER,
    OFFICIAL_REPO,
    OfficialReleaseChannel,
    REQUIRED_RELEASE_IMAGES,
    version_key,
)
from ._plan import (
    ENVIRONMENT_COMPONENTS,
    IMAGE_ENV_VARS,
    official_deployment_plan,
    release_fingerprint,
    release_image_vars,
    release_markers,
)
from ._deploy import (
    DEPLOYMENT_CHANNEL_ENV,
    OFFICIAL_RELEASE_MODE,
    RELEASE_MANIFEST_URL_ENV,
    SOURCE_DEPLOYMENT_MODE,
    deployment_channel,
    official_mode_env,
    official_release_mode,
    release_channel,
    release_image_vars_for,
    release_plan_for,
    release_source,
    resolve_release_for_deployment,
)
from ._models import (
    DeploymentPlan,
    OfficialReleaseManifest,
    ReleaseChannelError,
    ReleaseDowngradeError,
    ReleaseImage,
    ReleaseIntegrityError,
    ReleaseSource,
    ReleaseSummary,
    ReleaseUnavailable,
    ReleaseValidationError,
    VerifiedRelease,
)

__all__ = [
    "CORE_DEPLOYMENT_IMAGES",
    "CORE_FACTORY_IMAGES",
    "DEFAULT_MANIFEST_URL",
    "DEPLOYMENT_CHANNEL_ENV",
    "DeploymentPlan",
    "ENVIRONMENT_COMPONENTS",
    "IMAGE_ENV_VARS",
    "OFFICIAL_OWNER",
    "OFFICIAL_RELEASE_MODE",
    "OFFICIAL_REPO",
    "OfficialReleaseChannel",
    "OfficialReleaseManifest",
    "RELEASE_MANIFEST_URL_ENV",
    "REQUIRED_RELEASE_IMAGES",
    "ReleaseChannelError",
    "ReleaseDowngradeError",
    "ReleaseImage",
    "ReleaseIntegrityError",
    "ReleaseSource",
    "ReleaseSummary",
    "ReleaseUnavailable",
    "ReleaseValidationError",
    "SOURCE_DEPLOYMENT_MODE",
    "VerifiedRelease",
    "deployment_channel",
    "official_deployment_plan",
    "official_mode_env",
    "official_release_mode",
    "release_channel",
    "release_fingerprint",
    "release_image_vars",
    "release_image_vars_for",
    "release_markers",
    "release_plan_for",
    "release_source",
    "resolve_release_for_deployment",
    "version_key",
]
