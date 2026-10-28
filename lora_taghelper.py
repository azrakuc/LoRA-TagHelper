#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LoRA-TagHelper 互換ラッパー
"""
import runpy
from pathlib import Path

if __name__ == "__main__":
    target = Path(__file__).parent / "lora-taghelper.py"
    runpy.run_path(str(target), run_name="__main__")
