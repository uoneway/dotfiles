#!/bin/bash
# Keep the shell entry point used by dotfiles apply and the setup instructions.
exec python3 "$(dirname "$0")/install-manifest-skills.py"
