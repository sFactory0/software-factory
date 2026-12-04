"""Persistent Modal volumes that sandboxes mount."""

import modal

GRADLE_CACHE_PATH = "/root/.gradle/caches"
GRADLE_WRAPPER_PATH = "/root/.gradle/wrapper"

T3_USAGE_VOLUME_NAME = "t3code-usage-v2"
T3_STORAGE_MOUNT_PATH = "/root/.t3-storage"
DEFAULT_T3_USAGE_VOLUME = T3_USAGE_VOLUME_NAME


def get_gradle_volumes() -> dict[str, modal.Volume]:
    """Returns the Gradle cache and wrapper volume mounts for React Native."""
    return {
        GRADLE_CACHE_PATH: modal.Volume.from_name(
            "gradle-caches", create_if_missing=True
        ),
        GRADLE_WRAPPER_PATH: modal.Volume.from_name(
            "gradle-wrapper", create_if_missing=True
        ),
    }


def get_t3_usage_volume(name: str = T3_USAGE_VOLUME_NAME) -> modal.Volume:
    """Returns the persistent volume for T3 Code usage and transcripts."""
    return modal.Volume.from_name(name, create_if_missing=True)


def get_t3_usage_volumes(name: str = T3_USAGE_VOLUME_NAME) -> dict[str, modal.Volume]:
    """Returns the volume mount mapping for T3 Code usage persistence."""
    return {T3_STORAGE_MOUNT_PATH: get_t3_usage_volume(name)}
