#!/usr/bin/env python3
"""Verifier entry point for this OmniALE package."""
from pathlib import Path
from omniale_verifier import main

if __name__ == '__main__':
    raise SystemExit(main(Path(__file__).resolve().parents[1]))
