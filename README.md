# 📊 东电教务系统成绩爬虫

全自动登录融合门户 → OAuth2 跳转教务系统 → 查询成绩 → 有新成绩发邮件通知。

## 🚀 首次设置（仅需一次）

由于融合门户登录需要 **企业微信短信验证码**，你需要先在本地完成一次登录，然后保存登录状态供 GitHub Actions 复用。

### 1. 克隆仓库到本地

```bash
git clone <你的仓库地址>
cd scores-checker
```

### 2. 安装依赖

```bash
pip install -r requirements.txt
playwright install chromium
```

### 3. 本地运行首次登录设置

```bash
python main.py --setup
```

脚本会打开浏览器窗口，请手动：
- 输入用户名和密码
- 获取并输入企业微信短信验证码
- 点击登录

登录成功后，脚本会自动保存 `storage_state.json`。

### 4. 编码登录状态

```bash
python encode_state.py
```

复制输出的 base64 字符串（很长一段）。

### 5. 设置 GitHub Secrets

在 GitHub 仓库 → Settings → Secrets and variables → Actions → New repository secret，添加以下 Secret：

| Secret 名 | 值 |
|---|---|
| `STUDENT_USERNAME` | 你的学号（如 `2025302011115`） |
| `STUDENT_PASSWORD` | 融合门户密码 |
| `STORAGE_STATE` | **第 4 步复制的 base64 字符串** |
| `SMTP_USER` | 发送邮箱（如 `2991416008@qq.com`） |
| `SMTP_PASS` | QQ邮箱 SMTP 授权码（不是密码！） |
| `TO_EMAIL` | 接收邮箱（如 `1697415826@qq.com`） |

> **QQ邮箱 SMTP 授权码获取**：QQ邮箱 → 设置 → 账户 → POP3/SMTP服务 → 开启 → 生成授权码

### 6. 启用 Workflow

GitHub Actions 会自动按每 10 分钟频率运行，也可以手动触发：Actions → 成绩爬虫 → Run workflow。

## 🔄 登录状态过期怎么办？

如果收到 GitHub Actions 失败通知（登录状态过期），重新在本地执行一次：

```bash
python main.py --setup
python encode_state.py
# 复制新输出的 base64 → 更新 GitHub Secrets 中的 STORAGE_STATE
```

## 📁 项目结构

```
scores-checker/
├── main.py              # 主脚本（支持 --setup 模式）
├── encode_state.py      # 编码登录状态脚本
├── requirements.txt     # Python 依赖
├── last_scores.json     # 上次成绩记录（自动更新）
├── storage_state.json   # 登录状态缓存（不提交 Git）
├── README.md
└── .github/
    └── workflows/
        └── get-scores.yml  # GitHub Actions 配置
```

## ⚙️ 本地运行

```bash
pip install -r requirements.txt
playwright install chromium

# 首次设置（手动登录，保存状态）
python main.py --setup

# 之后可直接运行
python main.py
```

## 🔒 安全说明

- 密码和 SMTP 授权码通过 GitHub Secrets 存储，不会暴露在代码中
- `last_scores.json` 仅存储成绩数据，不包含密码
- `storage_state.json` 包含登录后的 cookies/session，不会被提交到 Git（应在 `.gitignore` 中）