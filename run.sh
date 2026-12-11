#!/usr/bin/env bash
# Run CallSign Reader with the project virtual environment.
cd "$(dirname "$0")" || exit 1

if [ ! -x ".venv/bin/python" ]; then
  echo "The virtual environment (.venv) was not found." >&2
  echo "Follow the setup steps in README.md to create it, then run this again." >&2
  exit 1
fi

if [ ! -f "config.toml" ]; then
  echo "config.toml was not found." >&2
  echo "Copy config.example.toml to config.toml and edit it, then run this again." >&2
  exit 1
fi

exec .venv/bin/python -m callsign_reader "$@"
