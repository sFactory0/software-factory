"""T3 image provisioning uses the tested source build before provider setup."""

import unittest
from unittest.mock import MagicMock, call, patch


class TestT3CodeImage(unittest.TestCase):
    def test_build_sandbox_image_does_not_stage_secrets_into_image(self):
        from shared import image

        for name in ("LOCAL_ANTIGRAVITY_SECRET", "LOCAL_OPENCODE_SECRET", "LOCAL_MODAL_SECRET", "LOCAL_CLOUDFLARE_SECRET"):
            self.assertFalse(hasattr(image, name))

    def test_browser_enabled_helper(self):
        from shared.image import browser_enabled

        self.assertFalse(browser_enabled())
        self.assertTrue(browser_enabled(browser=True))
        self.assertTrue(browser_enabled(t3=True))

    def test_build_sandbox_image_layers_t3(self):
        from shared import image

        with patch.object(image, "base_image") as base, patch.object(
            image, "add_local_files_if_present", side_effect=lambda img, *args: img,
        ) as add_files, patch.object(image, "install_t3_runtime", side_effect=lambda img: img) as install:
            first, browser, providers, final = [MagicMock() for _ in range(4)]
            base.run_commands.return_value = first
            first.run_commands.return_value = browser
            browser.run_commands.return_value = providers
            providers.env.return_value = final
            self.assertIs(image.build_sandbox_image(t3=True), final)
            install.assert_called_once_with(browser)
            browser.run_commands.assert_called_once_with(
                "chmod 755 /usr/local/bin/codexprofile",
                "chmod 755 /usr/local/bin/claudeprofile",
                f"npm install -g @openai/codex@{image.CODEX_VERSION} @anthropic-ai/claude-code@{image.CLAUDE_CODE_VERSION}",
                f"mkdir -p {image.T3_ANTIGRAVITY_VERSION_DIR}",
                f"curl -fsSL {image.T3_ANTIGRAVITY_URL} | tar -xz -C {image.T3_ANTIGRAVITY_VERSION_DIR}",
                f"chmod 0755 {image.T3_ANTIGRAVITY_VERSION_DIR}/antigravity",
                f"echo '{image.T3_INSTALL_COMPLETE_JSON}' > {image.T3_ANTIGRAVITY_VERSION_DIR}/.install-complete.json",
                f"echo '{image.T3_ACTIVE_JSON}' > {image.T3_ANTIGRAVITY_MANAGED_DIR}/active.json",
                "/opt/t3/t3 browser setup",
            )
            add_files.assert_has_calls([call(providers, [
                (image.LOCAL_T3_KEYBINDINGS, image.REMOTE_T3_KEYBINDINGS),
                (image.LOCAL_T3_WRAPPER, image.REMOTE_T3_WRAPPER),
            ])])
