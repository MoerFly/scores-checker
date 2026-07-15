#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
东北电力大学 教务系统 成绩爬虫
使用 Playwright 全自动登录 → OAuth2 → 查成绩 → 增量邮件通知

首次使用：
    python main.py --setup    # 在本地运行，手动完成登录（含短信验证码），保存登录状态

自动运行（GitHub Actions）：
    python main.py            # 从 STORAGE_STATE 环境变量加载登录状态，自动查成绩
"""

import sys
import io
import os
import json
import base64
import gzip
import tempfile
import argparse
import smtplib
import hashlib
import urllib.request
import urllib.parse
from itertools import groupby
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timezone, timedelta

# 北京时间 (UTC+8)
BEIJING_TZ = timezone(timedelta(hours=8))

def beijing_now():
    """返回北京时间"""
    return datetime.now(BEIJING_TZ).replace(tzinfo=None)

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout


# 修复 Windows cmd 的 GBK 编码问题（emoji 输出）
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


# ==================== 配置（从环境变量读取） ====================

USERNAME = os.environ.get("STUDENT_USERNAME", "2025302011115")
PASSWORD = os.environ.get("STUDENT_PASSWORD", "JunBrony20061124.")
SMTP_USER = os.environ.get("SMTP_USER", "2991416008@qq.com")
SMTP_PASS = os.environ.get("SMTP_PASS", "aaofvvavxogdddce")
TO_EMAIL = os.environ.get("TO_EMAIL", "1697415826@qq.com")

# 文件路径
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
LAST_SCORES_FILE = os.path.join(SCRIPT_DIR, "last_scores.json")
STORAGE_STATE_FILE = os.path.join(SCRIPT_DIR, "storage_state.json")

# 融合门户 & 教务系统 URL
PORTAL_LOGIN_URL = "https://my.neepu.edu.cn/sso/login"
PORTAL_HOME_URL = "https://my.neepu.edu.cn/portal/home"
JWXT_APP_URL = "https://my.neepu.edu.cn/portal/app"  # 应用页面，点击教务系统
SCORE_API_URL = "https://jwxt.neepu.edu.cn/jsxsd/kscj/cjcx_frm"


def normalize_scores(scores: list) -> list:
    """将新旧两种格式的成绩统一为 (课程名, 成绩) 对，用于指纹比对"""
    pairs = []
    for s in scores:
        name = s.get("course_name") or s.get("credit") or "?"
        score = s.get("score") or "?"
        pairs.append({"name": name, "score": score})
    return sorted(pairs, key=lambda x: (x["name"], x["score"]))


def compute_fingerprint(scores: list) -> str:
    """计算成绩列表的指纹，用于比对"""
    normalized = normalize_scores(scores)
    data = json.dumps(normalized, sort_keys=True, ensure_ascii=False)
    return hashlib.md5(data.encode()).hexdigest()


def load_last_scores():
    """加载上次保存的成绩"""
    if os.path.exists(LAST_SCORES_FILE):
        with open(LAST_SCORES_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"fingerprint": "", "scores": [], "updated_at": ""}


def save_last_scores(scores: list, fingerprint: str):
    """保存本次成绩"""
    with open(LAST_SCORES_FILE, "w", encoding="utf-8") as f:
        json.dump({
            "fingerprint": fingerprint,
            "scores": scores,
            "updated_at": beijing_now().strftime("%Y-%m-%d %H:%M:%S")
        }, f, ensure_ascii=False, indent=2)


def send_email(new_scores: list, all_scores: list):
    """发送成绩通知邮件"""
    subject = f"【{beijing_now().strftime('%Y-%m-%d')}】 教务处：成绩已更新"

    # 构建邮件正文
    body_lines = [
        f"<h2>成绩更新通知</h2>",
        f"<p>时间：{beijing_now().strftime('%Y-%m-%d %H:%M:%S')}</p>",
        f"<p>新增 <b>{len(new_scores)}</b> 门课程成绩：</p>",
        f"<hr>",
    ]

    if new_scores:
        body_lines.append('<table border="1" cellpadding="6" cellspacing="0" style="border-collapse:collapse">')
        body_lines.append('<tr style="background:#4472C4;color:white">')
        body_lines.append('<th>学年</th><th>学期</th><th>课程名称</th><th>成绩</th><th>绩点</th>')
        body_lines.append('</tr>')
        for s in new_scores:
            body_lines.append('<tr>')
            body_lines.append(f'<td>{s.get("school_year","")}</td>')
            body_lines.append(f'<td>{s.get("semester","")}</td>')
            body_lines.append(f'<td>{s.get("course_name","")}</td>')
            body_lines.append(f'<td>{s.get("score","")}</td>')
            body_lines.append(f'<td>{s.get("gpa","")}</td>')
            body_lines.append('</tr>')
        body_lines.append('</table>')

    body_lines.append(f"<hr><p>当前共 <b>{len(all_scores)}</b> 门课程有成绩。</p>")
    body_lines.append("<p><i>本邮件由 GitHub Actions 自动发送</i></p>")

    html = "\n".join(body_lines)

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = SMTP_USER
    msg["To"] = TO_EMAIL
    msg.attach(MIMEText(html, "html", "utf-8"))

    try:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            # GitHub Actions：使用 Bark 推送（通过 HTTPS，不受网络封锁）
            bark_key = os.environ.get("BARK_KEY", "").strip()
            if bark_key:
                # 构建推送内容（只保留课程名称和成绩）
                text_lines = []
                for s in new_scores:
                    name = s.get('course_name') or s.get('credit') or '?'
                    score = s.get('score') or '?'
                    text_lines.append(f"{name}：{score}")
                text_body = "\n".join(text_lines)

                # POST 方式发送 JSON（中文不会产生 ????）
                bark_url = f"https://api.day.app/{bark_key}/"
                post_data = json.dumps({
                    "title": subject,
                    "body": text_body,
                    "icon": "https://www.neepu.edu.cn/__local/D/AD/69/CFDAE7FBF90F822C40E10BBBEE5_594E509B_1543E4.jpg"
                }, ensure_ascii=False).encode("utf-8")
                req = urllib.request.Request(
                    bark_url,
                    data=post_data,
                    headers={"Content-Type": "application/json"}
                )
                resp = urllib.request.urlopen(req, timeout=10)
                result = json.loads(resp.read())
                if result.get("code") == 200:
                    print("✅ Bark 推送成功")
                else:
                    print(f"⚠️ Bark 推送异常: {result}")
            else:
                print("⚠️ BARK_KEY 未设置，跳过推送")
        else:
            # 本地运行：使用 SMTP 发送邮件
            server = smtplib.SMTP_SSL("smtp.qq.com", 465)
            server.login(SMTP_USER, SMTP_PASS)
            server.sendmail(SMTP_USER, [TO_EMAIL], msg.as_string())
            server.quit()
            print(f"✅ 邮件已发送到 {TO_EMAIL}")
    except Exception as e:
        print(f"❌ 发送失败: {e}")


def parse_score_table(page, save_debug=False):
    """解析成绩表格。save_debug=True 时保存原始表格 HTML 用于调试。"""
    scores = []

    try:
        # 等待表格加载
        page.wait_for_selector("table", timeout=10000)

        # 调试模式：保存表格 HTML
        if save_debug:
            debug_html = page.evaluate("""
                () => {
                    const tables = document.querySelectorAll('table');
                    let html = 'Found ' + tables.length + ' tables\\n\\n';
                    tables.forEach((table, idx) => {
                        html += '=== TABLE ' + idx + ' ===\\n';
                        html += table.outerHTML.substring(0, 3000) + '\\n\\n';
                        // 打印表头
                        const headers = table.querySelectorAll('th');
                        html += 'Headers: ';
                        headers.forEach(h => html += '[' + h.innerText.trim() + '] ');
                        html += '\\n\\n';
                    });
                    return html;
                }
            """)
            debug_path = os.path.join(SCRIPT_DIR, "debug_table.html")
            with open(debug_path, "w", encoding="utf-8") as f:
                f.write(debug_html)
            print(f"  🔍 调试：表格 HTML 已保存到 {debug_path}")

        # 提取表头和所有行数据（用于分析表格结构）
        all_cells = page.evaluate("""
            () => {
                const tables = document.querySelectorAll('table');
                const result = {headers: [], sample_rows: []};
                // 找有 th 的表格
                for (let t = 0; t < tables.length; t++) {
                    const table = tables[t];
                    const headers = table.querySelectorAll('th');
                    if (headers.length > 0) {
                        result.headers = Array.from(headers).map(h => h.innerText.trim());
                        // 取前 3 行数据作为样本
                        const rows = table.querySelectorAll('tr');
                        for (let i = 1; i < Math.min(rows.length, 4); i++) {
                            const cells = rows[i].querySelectorAll('td');
                            result.sample_rows.push(
                                Array.from(cells).map(c => c.innerText.trim())
                            );
                        }
                        break;
                    }
                }
                return result;
            }
        """)

        if all_cells.get('headers'):
            print(f"  🔍 表格列头: {all_cells['headers']}")
            print(f"  🔍 示例数据: {all_cells['sample_rows'][:2]}")

        # 使用 JavaScript 提取表格数据
        scores = page.evaluate("""
            () => {
                const rows = document.querySelectorAll('table tr');
                const result = [];
                // 跳过表头（第一行）
                for (let i = 1; i < rows.length; i++) {
                    const cells = rows[i].querySelectorAll('td');
                    if (cells.length >= 5) {
                        const score = cells[4]?.innerText?.trim() || '';
                        // 跳过空行和非数字成绩（如"未通过"等）
                        if (score && score !== '成绩' && cells[3]?.innerText?.trim()) {
                            // 跳过绩点列（包含"请评教"等非数字内容）
                            result.push({
                                school_year: cells[0]?.innerText?.trim() || '',
                                course_code: cells[2]?.innerText?.trim() || '',
                                course_name: cells[3]?.innerText?.trim() || '',
                                score: score
                            });
                        }
                    }
                }
                return result;
            }
        """)

    except PlaywrightTimeout:
        print("⚠️ 成绩表格未找到（可能还未出成绩）")
        return []

    return scores


def load_storage_state():
    """
    加载登录状态。
    优先使用本地 storage_state.json 文件，
    其次从环境变量 STORAGE_STATE 加载。
    返回文件路径，如果都没有则返回 None。
    """
    # 优先使用本地文件
    if os.path.exists(STORAGE_STATE_FILE):
        print(f"  [INFO] 使用本地登录状态文件: {STORAGE_STATE_FILE}")
        return STORAGE_STATE_FILE

    # 本地没有，尝试从环境变量加载
    state_b64 = os.environ.get("STORAGE_STATE", "").strip()
    if not state_b64:
        print("  [INFO] 未找到登录状态，将走普通登录流程")
        return None

    try:
        # Base64 解码 → Gzip 解压
        compressed = base64.b64decode(state_b64)
        state_json = gzip.decompress(compressed)

        # 写入临时文件
        tmp = tempfile.NamedTemporaryFile(mode="wb", suffix=".json", delete=False)
        tmp.write(state_json)
        tmp.close()
        print(f"  [INFO] 已从环境变量加载登录状态（{len(state_json)} 字节）")
        return tmp.name
    except Exception as e:
        print(f"  [WARN] 解析 STORAGE_STATE 失败: {e}")
        return None


def setup_mode():
    """
    交互式首次登录设置模式。
    打开可见浏览器，让用户手动完成登录（含短信验证码），
    登录成功后自动保存 storage_state.json。
    """
    print("=" * 60)
    print("🔧 首次登录设置模式")
    print("=" * 60)
    print()
    print("即将打开浏览器窗口，请手动完成以下操作：")
    print("  1. 输入用户名和密码")
    print("  2. 获取并输入企业微信短信验证码")
    print("  3. 点击登录")
    print()
    print("脚本将自动检测登录成功并保存登录状态。")
    print("=" * 60)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,  # 显示浏览器窗口
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
            ]
        )

        context = browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/150.0.0.0 Safari/537.36"
            )
        )

        page = context.new_page()

        try:
            print("\n📝 正在打开融合门户登录页面...")
            page.goto(PORTAL_LOGIN_URL, wait_until="load", timeout=30000)

            print("\n⏳ 请在浏览器窗口中完成登录...（最多等待 5 分钟）")
            print("  提示：如果需要短信验证码，请查看企业微信获取。")

            # 等待登录成功（URL 跳转到 portal/home）
            try:
                page.wait_for_url("**/portal/home*", timeout=300000)  # 5 分钟
                print("\n✅ 登录成功！正在保存登录状态...")

                # 保存 storage state
                context.storage_state(path=STORAGE_STATE_FILE)
                print(f"✅ 登录状态已保存到: {STORAGE_STATE_FILE}")

                # 提示下一步
                print()
                print("=" * 60)
                print("🎉 设置完成！接下来请执行以下步骤：")
                print()
                print("  1. 运行编码脚本生成密钥：")
                print(f"     python encode_state.py")
                print()
                print("  2. 将输出的 base64 字符串添加到 GitHub Secrets：")
                print("     变量名: STORAGE_STATE")
                print(f"     位置: GitHub → Settings → Secrets and variables → Actions")
                print()
                print("  3. 提交代码并推送到 GitHub，之后每 10 分钟自动运行")
                print("=" * 60)

            except PlaywrightTimeout:
                print("\n❌ 登录超时（5 分钟），请重试。")
                # 截图帮助排查
                try:
                    page.screenshot(path="setup_timeout.png")
                    print("📸 已保存截图 setup_timeout.png")
                except Exception:
                    pass

        except Exception as e:
            print(f"\n❌ 设置过程出错: {e}")
            try:
                page.screenshot(path="setup_error.png")
                print("📸 已保存截图 setup_error.png")
            except Exception:
                pass

        finally:
            print("\n正在关闭浏览器...")
            browser.close()

    print("🏁 设置流程结束")


def run(use_setup_mode=False):
    """主运行函数"""
    if use_setup_mode:
        setup_mode()
        return

    print("=" * 50)
    print(f"🚀 启动成绩爬虫 - {beijing_now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 50)

    # 尝试加载登录状态
    state_file = load_storage_state()

    with sync_playwright() as p:
        # 启动 Chromium 浏览器
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
            ]
        )

        # 创建 context（如果有 storage_state 则加载）
        context_kwargs = {
            "viewport": {"width": 1920, "height": 1080},
            "user_agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/150.0.0.0 Safari/537.36"
            )
        }

        if state_file:
            context_kwargs["storage_state"] = state_file
            print("  [INFO] 使用缓存的登录状态，跳过登录步骤")

        context = browser.new_context(**context_kwargs)
        page = context.new_page()

        try:
            if state_file:
                # ==================== 有缓存登录状态：直接进入教务系统 ====================
                print("\n📝 步骤 1：使用缓存状态进入教务系统（OAuth2 自动跳转）...")

                jwxt_oauth_url = (
                    "https://jwxt.neepu.edu.cn/Logon.do?method=logonByDBDLOauth2"
                )

                page.goto(jwxt_oauth_url, wait_until="networkidle", timeout=30000)

                # 检查是否被重定向回登录页（说明 session 过期）
                current_url = page.url
                if "sso/login" in current_url or "login" in current_url.lower() and "jwxt" not in current_url.lower():
                    print("  ⚠️ 登录状态已过期，被重定向到登录页面！")
                    print("  💡 请在本地重新运行 `python main.py --setup` 更新登录状态")
                    page.screenshot(path="session_expired.png")
                    print("  📸 已保存截图 session_expired.png")
                    return

                # 等待教务系统主页加载
                try:
                    page.wait_for_url("**/jsxsd/framework/xsMainV.htmlx*", timeout=30000)
                    print("✅ 教务系统进入成功（使用缓存状态）")
                except PlaywrightTimeout:
                    print(f"  ⚠️ 教务系统进入超时，当前 URL: {page.url}")
                    print("  💡 登录状态可能已过期，请在本地重新运行 `python main.py --setup`")
                    page.screenshot(path="jwxt_timeout.png")
                    return

                page.wait_for_load_state("networkidle")

            else:
                # ==================== 无缓存：走完整登录流程 ====================
                print("\n📝 步骤 1：登录融合门户...")

                page.goto(PORTAL_LOGIN_URL, wait_until="load", timeout=30000)
                page.wait_for_timeout(3000)

                # 检查是否有 iframe（很多高校的融合门户用 iframe 嵌入登录表单）
                login_frame = page.main_frame
                frames = page.frames
                for frame in frames:
                    if frame != page.main_frame:
                        try:
                            frame.wait_for_selector("input[name='username']", timeout=3000)
                            login_frame = frame
                            print(f"  [DEBUG] 在 iframe 中找到登录表单: {frame.url[:80]}")
                            break
                        except Exception:
                            continue

                # 等待用户名输入框出现
                try:
                    login_frame.wait_for_selector("input[name='username']", timeout=15000)
                    print("  [DEBUG] 已找到用户名输入框")
                except PlaywrightTimeout:
                    print("  [ERROR] 未找到用户名输入框，打印页面信息...")
                    print(f"  当前 URL: {page.url}")
                    print(f"  页面标题: {page.title()}")
                    print(f"  iframe 数量: {len(page.frames)}")
                    raise

                # 填写用户名和密码
                login_frame.fill("input[name='username']", USERNAME)
                login_frame.fill("input[name='password']", PASSWORD)
                print("  [DEBUG] 已填写用户名和密码")

                # 点击登录按钮 - 尝试多种选择器
                submit_selectors = [
                    "button[type='submit']",
                    "input[type='submit']",
                    "button:has-text('登录')",
                    "input[value='登录']",
                    "a:has-text('登录')",
                    ".login-btn",
                    "#login-btn",
                    "[class*='login'] button",
                    "form button",
                    "form input[type='submit']",
                ]

                clicked = False
                for sel in submit_selectors:
                    try:
                        btn = login_frame.locator(sel).first
                        if btn.is_visible(timeout=2000):
                            btn.click()
                            clicked = True
                            print(f"  [DEBUG] 使用选择器 '{sel}' 点击登录按钮")
                            break
                    except Exception:
                        continue

                if not clicked:
                    print("  [WARN] 未找到登录按钮，尝试按回车提交")
                    login_frame.press("input[name='password']", "Enter")

                # 等待登录完成
                page.wait_for_timeout(3000)
                print(f"  [DEBUG] 点击后当前 URL: {page.url}")
                try:
                    page.wait_for_url("**/portal/home*", timeout=30000)
                    print("✅ 融合门户登录成功")
                except PlaywrightTimeout:
                    print(f"  [WARN] 未跳转到 portal/home，当前 URL: {page.url}")
                    # 检查是否出现了错误提示或验证码页面
                    error_text = page.evaluate("() => document.body.innerText.slice(0, 500)")
                    print(f"  [DEBUG] 页面文本片段: {error_text[:300]}")
                    print("  ⚠️ 可能遇到了验证码，请在本地运行 `python main.py --setup`")
                    page.screenshot(path="login_failed.png")
                    return

                page.wait_for_timeout(2000)

                # ==================== 步骤 2：进入教务系统（自动 OAuth2） ====================
                print("\n📝 步骤 2：进入教务系统（OAuth2 自动跳转）...")

                jwxt_oauth_url = (
                    "https://jwxt.neepu.edu.cn/Logon.do?method=logonByDBDLOauth2"
                )

                page.goto(jwxt_oauth_url, wait_until="networkidle")

                try:
                    page.wait_for_url("**/jsxsd/framework/xsMainV.htmlx*", timeout=30000)
                    print("✅ 教务系统进入成功")
                except PlaywrightTimeout:
                    print(f"  ⚠️ 教务系统进入超时，当前 URL: {page.url}")
                    raise

                page.wait_for_load_state("networkidle")

            # ==================== 步骤 3：导航到成绩查询页面 ====================
            print("\n📝 步骤 3：进入成绩查询页面...")

            page.goto(SCORE_API_URL, wait_until="networkidle")
            page.wait_for_timeout(3000)

            # 可能需要点击查询按钮
            try:
                query_btn = page.locator("button:has-text('查询')").or_(
                    page.locator("input[type='button'][value*='查询']")
                ).or_(
                    page.locator("a:has-text('查询')")
                ).or_(
                    page.locator("input[type='submit']")
                )
                if query_btn.count() > 0:
                    query_btn.first.click()
                    page.wait_for_timeout(5000)
            except Exception:
                pass

            # ==================== 步骤 4：解析成绩 ====================
            print("\n📝 步骤 4：解析成绩数据...")

            scores = parse_score_table(page)

            if not scores:
                # 如果表格解析为空，尝试其他方式
                frames = page.frames
                for frame in frames:
                    try:
                        frame_scores = frame.evaluate("""
                            () => {
                                const rows = document.querySelectorAll('table tr');
                                const result = [];
                                for (let i = 1; i < rows.length; i++) {
                                    const cells = rows[i].querySelectorAll('td');
                                    if (cells.length >= 5) {
                                        const score = cells[4]?.innerText?.trim() || '';
                                        if (score && score !== '成绩' && cells[1]?.innerText?.trim()) {
                                            result.push({
                                                semester: cells[0]?.innerText?.trim() || '',
                                                course: cells[1]?.innerText?.trim() || '',
                                                score: score,
                                                credit: cells[3]?.innerText?.trim() || '',
                                                gpa: cells[5]?.innerText?.trim() || ''
                                            });
                                        }
                                    }
                                }
                                return result;
                            }
                        """)
                        if frame_scores:
                            scores = frame_scores
                            break
                    except Exception:
                        continue

            print(f"📊 本次共解析到 {len(scores)} 门成绩")
            for s in scores:
                print(f"   {s.get('course','?')}: {s.get('score','?')}")

            # ==================== 步骤 5：增量对比 ====================
            print("\n📝 步骤 5：增量对比...")

            current_fingerprint = compute_fingerprint(scores)
            last_data = load_last_scores()
            last_fingerprint = last_data.get("fingerprint", "")
            last_count = len(last_data.get("scores", []))

            if not scores:
                print("⚠️ 未解析到任何成绩，跳过")
            elif current_fingerprint == last_fingerprint:
                print(f"ℹ️ 成绩无变化（共 {len(scores)} 门），不发送邮件")
            else:
                # 找出新增的成绩
                old_courses = {(s.get("course_name") or s.get("credit"), s.get("score"))
                               for s in last_data.get("scores", [])}
                new_scores = [s for s in scores
                              if (s.get("course_name") or s.get("credit"), s.get("score")) not in old_courses]

                print(f"🆕 检测到新成绩：{len(new_scores)} 门（总数 {last_count} → {len(scores)}）")

                # 发送邮件
                send_email(new_scores, scores)

                # 保存新的成绩
                save_last_scores(scores, current_fingerprint)
                print("💾 成绩数据已更新")

        except PlaywrightTimeout as e:
            print(f"❌ 超时错误: {e}")
            try:
                page.screenshot(path="error_screenshot.png")
                print("📸 已保存错误截图 error_screenshot.png")
            except Exception:
                pass
            raise

        except Exception as e:
            print(f"❌ 运行出错: {e}")
            try:
                page.screenshot(path="error_screenshot.png")
                print("📸 已保存错误截图 error_screenshot.png")
            except Exception:
                pass
            raise

        finally:
            # 只清理从环境变量创建的临时文件，不删本地 storage_state.json
            if state_file and state_file != STORAGE_STATE_FILE and os.path.exists(state_file):
                try:
                    os.unlink(state_file)
                except Exception:
                    pass
            browser.close()

    print("\n" + "=" * 50)
    print("🏁 任务完成")
    print("=" * 50)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="东北电力大学教务系统成绩爬虫"
    )
    parser.add_argument(
        "--setup",
        action="store_true",
        help="交互式首次登录设置模式（需要在本地运行，会打开浏览器窗口）"
    )
    args = parser.parse_args()

    run(use_setup_mode=args.setup)