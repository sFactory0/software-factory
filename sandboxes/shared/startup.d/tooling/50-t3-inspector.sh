if [ "${ENABLE_T3:-}" = "1" ]; then
    cat << 'EOF' > /usr/local/bin/check-t3
#!/usr/bin/env bash
echo "=== T3 Code Binary ===" && which t3 && t3 --version
echo "=== GitHub CLI ===" && (which gh && gh --version || echo "gh not found")
echo "=== GitHub Auth Status ===" && (gh auth status 2>&1 | grep -v 'Token:' || true)
echo "=== T3 Public URL ===" && cat /root/.t3/public_url 2>/dev/null || true
echo "=== T3 Runtime State ===" && cat /root/.t3/userdata/server-runtime.json 2>/dev/null || true
echo "=== T3 Code Process ===" && ps aux | grep [t]3
echo "=== T3 Server Log ===" && tail -n 20 /tmp/t3.log 2>/dev/null || true
echo "=== Listening Sockets ===" && (ss -tulpn 2>/dev/null | grep 3775 || netstat -tulpn 2>/dev/null | grep 3775 || true)
echo "=== T3 Settings ===" && cat /root/.t3/userdata/settings.json 2>/dev/null || true
echo "=== T3 Usage Persistence ===" && (/usr/local/bin/t3-usage-sync status 2>/dev/null || echo "t3-usage-sync not available")
echo "=== T3 Usage Sync Daemon ===" && (ps aux | grep [t]3_usage_sync || ps aux | grep [t]3-usage-sync || echo "t3-usage-sync not running")
echo "=== T3 Storage Volume Contents ===" && (ls -la /root/.t3-storage/ 2>/dev/null || echo "storage not mounted")
echo "=== T3 Usage Cache Files ===" && (ls -la /root/.t3/userdata/usage* 2>/dev/null || true)
echo "=== T3 Antigravity Token ===" && ls -la /root/.t3/userdata/providers/antigravity/*/antigravity-acp/acp_token.json 2>/dev/null || true
echo "=== T3 OpenCode Config ===" && ls -la /root/.config/opencode/opencode.json /root/.config/opencode/opencode.env 2>/dev/null || true
echo "=== T3 Browser Sandbox Env ===" && echo "T3CODE_SERVER_BROWSER_SANDBOX=${T3CODE_SERVER_BROWSER_SANDBOX:-unset}"
EOF
    chmod +x /usr/local/bin/check-t3 2>/dev/null || true
fi

