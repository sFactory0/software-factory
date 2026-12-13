if [ "${ENABLE_SOPS:-}" = "1" ]; then
    if [ -s ~/.config/sops/age/keys.txt ]; then
        echo "🔐 SOPS credentials retained in sandbox (~/.config/sops/age/keys.txt)."
    else
        echo "🔐 SOPS enabled, but this sandbox holds no age key file: only factory-repository sandboxes receive the age private key."
    fi
    export SOPS_AGE_KEY_FILE="/root/.config/sops/age/keys.txt"
    export SOPS_AGE_KEY="$AGE_PRIVATE_KEY"

    if [ -n "${STAGING_AGE_PRIVATE_KEY:-}" ]; then
        mkdir -p /root/.config/sops/age
        grep -qxF -- "$STAGING_AGE_PRIVATE_KEY" /root/.config/sops/age/keys.txt 2>/dev/null || printf '%s\n' "$STAGING_AGE_PRIVATE_KEY" >> /root/.config/sops/age/keys.txt
        chmod 600 /root/.config/sops/age/keys.txt
    fi

    grep -qxF 'export SOPS_AGE_KEY_FILE="/root/.config/sops/age/keys.txt"' ~/.bashrc 2>/dev/null || echo 'export SOPS_AGE_KEY_FILE="/root/.config/sops/age/keys.txt"' >> ~/.bashrc
    grep -qxF "export SOPS_AGE_KEY=\"$AGE_PRIVATE_KEY\"" ~/.bashrc 2>/dev/null || echo "export SOPS_AGE_KEY=\"$AGE_PRIVATE_KEY\"" >> ~/.bashrc
    grep -qxF "export AGE_PRIVATE_KEY=\"$AGE_PRIVATE_KEY\"" ~/.bashrc 2>/dev/null || echo "export AGE_PRIVATE_KEY=\"$AGE_PRIVATE_KEY\"" >> ~/.bashrc

    # Also persist to /etc/environment for non-interactive / login session consistency
    grep -qxF 'SOPS_AGE_KEY_FILE="/root/.config/sops/age/keys.txt"' /etc/environment 2>/dev/null || echo 'SOPS_AGE_KEY_FILE="/root/.config/sops/age/keys.txt"' >> /etc/environment
    grep -qxF "SOPS_AGE_KEY=\"$AGE_PRIVATE_KEY\"" /etc/environment 2>/dev/null || echo "SOPS_AGE_KEY=\"$AGE_PRIVATE_KEY\"" >> /etc/environment
    grep -qxF "AGE_PRIVATE_KEY=\"$AGE_PRIVATE_KEY\"" /etc/environment 2>/dev/null || echo "AGE_PRIVATE_KEY=\"$AGE_PRIVATE_KEY\"" >> /etc/environment

    # Also persist to /etc/profile.d for system-wide login shell activation
    cat << EOF > /etc/profile.d/sops.sh
export SOPS_AGE_KEY_FILE="/root/.config/sops/age/keys.txt"
export SOPS_AGE_KEY="$AGE_PRIVATE_KEY"
export AGE_PRIVATE_KEY="$AGE_PRIVATE_KEY"
EOF
    chmod +x /etc/profile.d/sops.sh 2>/dev/null || true

    # Install on-demand inspection utility
    cat << 'EOF' > /usr/local/bin/check-sops
#!/usr/bin/env bash
echo "=== SOPS Version ===" && sops --version
echo "=== Age Key File ===" && ls -la ~/.config/sops/age/keys.txt 2>/dev/null || echo "Missing"
echo "=== Environment Variables ==="
echo "SOPS_AGE_KEY_FILE: ${SOPS_AGE_KEY_FILE:-}"
echo "SOPS_AGE_KEY: ${SOPS_AGE_KEY:+[SET]}"
echo "AGE_PRIVATE_KEY: ${AGE_PRIVATE_KEY:+[SET]}"
if [ -f ~/.config/sops/age/keys.txt ]; then
    echo "Key file exists and contains $(wc -l < ~/.config/sops/age/keys.txt) lines."
fi
EOF
    chmod +x /usr/local/bin/check-sops 2>/dev/null || true
else
    # Unconditionally scrub AGE_PRIVATE_KEY and temporary SOPS state across all sandboxes
    if [ -n "${AGE_PRIVATE_KEY:-}" ] || [ -d ~/.config/sops ]; then
        rm -rf ~/.config/sops
        echo "🧹 Purged temporary SOPS credentials (~/.config/sops)."
        grep -qxF "unset AGE_PRIVATE_KEY" ~/.bashrc 2>/dev/null || echo "unset AGE_PRIVATE_KEY" >> ~/.bashrc
        unset AGE_PRIVATE_KEY
    fi
fi
