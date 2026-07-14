#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""诊断融合门户登录页面结构"""
import sys
import io

# 修复 Windows cmd 的编码问题
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")

from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(
        headless=True,
        args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
    )
    context = browser.new_context(viewport={"width": 1920, "height": 1080})
    page = context.new_page()

    print("正在加载融合门户登录页面...")
    page.goto("https://my.neepu.edu.cn/sso/login", wait_until="networkidle", timeout=30000)
    page.wait_for_timeout(3000)

    # 截图
    page.screenshot(path="diagnose_login.png", full_page=True)
    print("[OK] 截图已保存: diagnose_login.png")

    print(f"[INFO] 页面标题: {page.title()}")
    print(f"[INFO] 当前URL: {page.url}")
    print()

    # 检查所有 iframe
    frames = page.frames
    print(f"[INFO] iframe 数量: {len(frames)}")
    for i, frame in enumerate(frames):
        print(f"  Frame #{i}: url={frame.url[:120]}")

    # 主页面查找所有可能的交互元素
    selectors = [
        "button",
        'input[type="submit"]',
        'input[type="button"]',
        "a.btn",
        'a[class*="login"]',
        'button[type="button"]',
        '[class*="submit"]',
        '[class*="login-btn"]',
        '[id*="login"]',
        '[id*="submit"]',
        "form input",
        "form button",
        "form a",
    ]

    print("\n[SCAN] 主页面元素扫描:")
    for sel in selectors:
        try:
            count = page.locator(sel).count()
            if count > 0:
                for i in range(min(count, 3)):
                    el = page.locator(sel).nth(i)
                    visible = el.is_visible()
                    text = el.inner_text()[:100].replace("\n", " ") if visible else "(隐藏)"
                    html = page.evaluate("(el) => el.outerHTML.slice(0, 400)", el.element_handle())
                    print(f"  [{sel}] #{i}: visible={visible} text=\"{text}\"")
                    print(f"    HTML: {html}")
        except Exception as e:
            pass

    # 也检查 iframe 内部
    for fi, frame in enumerate(frames):
        if frame == page.main_frame:
            continue
        print(f"\n[SCAN] Frame #{fi} 元素扫描:")
        for sel in selectors:
            try:
                count = frame.locator(sel).count()
                if count > 0:
                    for i in range(min(count, 2)):
                        el = frame.locator(sel).nth(i)
                        visible = el.is_visible()
                        text = el.inner_text()[:100].replace("\n", " ") if visible else "(隐藏)"
                        print(f"  [{sel}] #{i}: visible={visible} text=\"{text}\"")
            except Exception:
                pass

    # 获取页面完整 HTML 的前 5000 字符
    html_snippet = page.evaluate("() => document.documentElement.outerHTML.slice(0, 5000)")
    print(f"\n[HTML] 页面 HTML 前段 (5000 字符):")
    print(html_snippet)

    browser.close()
    print("\n[DONE] 诊断完成")