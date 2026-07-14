#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
将 storage_state.json 压缩并编码为 base64 字符串，
复制输出结果到 GitHub Secrets → STORAGE_STATE
"""

import os
import sys
import io
import base64
import gzip

# 修复 Windows cmd 的 GBK 编码问题（emoji 输出）
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
STORAGE_STATE_FILE = os.path.join(SCRIPT_DIR, "storage_state.json")


def main():
    if not os.path.exists(STORAGE_STATE_FILE):
        print(f"❌ 未找到 {STORAGE_STATE_FILE}")
        print("   请先运行 `python main.py --setup` 生成登录状态文件")
        sys.exit(1)

    # 读取文件
    with open(STORAGE_STATE_FILE, "rb") as f:
        raw_data = f.read()

    original_size = len(raw_data)
    print(f"📄 原始大小: {original_size} 字节 ({original_size / 1024:.1f} KB)")

    # Gzip 压缩
    compressed = gzip.compress(raw_data, compresslevel=9)
    compressed_size = len(compressed)
    print(f"📦 压缩后: {compressed_size} 字节 ({compressed_size / 1024:.1f} KB)")
    print(f"📊 压缩率: {compressed_size / original_size * 100:.1f}%")

    # Base64 编码
    encoded = base64.b64encode(compressed).decode("ascii")
    encoded_size = len(encoded)
    print(f"🔑 Base64 编码后: {encoded_size} 字符 ({encoded_size / 1024:.1f} KB)")

    print()
    print("=" * 60)
    print("以下是 STORAGE_STATE 的值，请复制到 GitHub Secrets：")
    print("=" * 60)
    print()
    print(encoded)
    print()
    print("=" * 60)
    print("操作步骤：")
    print("  1. GitHub 仓库 → Settings → Secrets and variables → Actions")
    print("  2. 点击 'New repository secret'")
    print("  3. Name: STORAGE_STATE")
    print(f"  4. Secret: [复制上面 {encoded_size} 字符的 base64 字符串]")
    print("  5. 点击 'Add secret'")
    print("=" * 60)


if __name__ == "__main__":
    main()