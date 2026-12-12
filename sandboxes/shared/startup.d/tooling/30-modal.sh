if [ "${ENABLE_MODAL:-}" = "1" ]; then
    VENV_DIR="$TARGET_DIR/.venv"
    RESOLVER_DIR="/opt/sf-worktree-bin"
    if [ ! -d "$VENV_DIR" ]; then
        echo "⚡ Creating virtual environment at $VENV_DIR..."
        uv venv --seed "$VENV_DIR"
    fi

    grep -qxF "source $VENV_DIR/bin/activate" ~/.bashrc 2>/dev/null || echo "source $VENV_DIR/bin/activate" >> ~/.bashrc
    grep -qxF "VIRTUAL_ENV=\"$VENV_DIR\"" /etc/environment 2>/dev/null || echo "VIRTUAL_ENV=\"$VENV_DIR\"" >> /etc/environment

    # ADR 0174: the worktree resolver stays ahead of the Sandbox Virtualenv. It is
    # appended after the activation line so a new shell prepends it last and wins.
    if [ -d "$RESOLVER_DIR" ]; then
        export PATH="$RESOLVER_DIR:$PATH"
        grep -qxF 'export PATH="/opt/sf-worktree-bin:$PATH"' ~/.bashrc 2>/dev/null || echo 'export PATH="/opt/sf-worktree-bin:$PATH"' >> ~/.bashrc
    fi

    # Also persist to /etc/profile.d for system-wide login shell activation
    if [[ "$VENV_DIR" != *tmp* ]] && [ -d /etc/profile.d ]; then
        cat << EOF > /etc/profile.d/python-venv.sh
if [ -f "$VENV_DIR/bin/activate" ]; then
    source "$VENV_DIR/bin/activate"
fi
if [ -d "$RESOLVER_DIR" ]; then
    PATH="$RESOLVER_DIR:\$PATH"
    export PATH
fi
EOF
        chmod +x /etc/profile.d/python-venv.sh 2>/dev/null || true
    fi

    if [ "${RESUME_SNAPSHOT:-0}" != "1" ] || [ ! -x "$VENV_DIR/bin/modal" ]; then
        echo "⚡ Installing Modal client package into .venv..."
        uv pip install --python "$VENV_DIR/bin/python" --quiet modal
    fi

    # Quick verification banner
    PYTHON_VER=$("$VENV_DIR/bin/python3" --version 2>&1 | cut -d' ' -f2 || echo "Not found")
    PIP_VER=$("$VENV_DIR/bin/pip" --version 2>&1 | cut -d' ' -f2 || echo "Not found")
    MODAL_VER=$("$VENV_DIR/bin/modal" --version 2>&1 | cut -d' ' -f3 || echo "Installed")

    echo "⚡ Modal Development Tooling Active:"
    echo "   • Virtualenv: $VENV_DIR"
    echo "   • Python: $PYTHON_VER"
    echo "   • Pip: $PIP_VER"
    echo "   • Modal SDK: $MODAL_VER"

    # Inspect the environment the current worktree selects, not the main checkout's venv.
    cat << 'EOF' > /usr/local/bin/check-modal
#!/usr/bin/env bash
if [ -x /usr/local/bin/check-software-factory ]; then
    exec /usr/local/bin/check-software-factory --python
fi
echo "check-modal: /usr/local/bin/check-software-factory is missing; relaunch from an image that includes the context report." >&2
exit 1
EOF
    chmod +x /usr/local/bin/check-modal 2>/dev/null || true
    ln -sf /usr/local/bin/check-modal /usr/local/bin/check-python
fi

