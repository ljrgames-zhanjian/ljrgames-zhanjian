# 小游戏站（线上版）

把本地的小游戏站搬到网上，别人通过网址就能访问。
本版本使用 **Render（网站托管） + Neon（免费云数据库）**，数据永久保存、重启不丢。

## 文件说明

| 文件 | 作用 |
|------|------|
| `app.py` | 网站后端（Flask） |
| `index.html` | 网站前端（界面） |
| `requirements.txt` | 需要安装的库 |
| `.gitignore` | 告诉 git 哪些文件不提交 |

## 部署步骤（总共 3 个网站要注册）

### 第 1 步：注册 GitHub
1. 打开 https://github.com ，点 **Sign up** 注册一个账号。
2. 验证邮箱、设置用户名和密码。
3. 记住你的**用户名**和**密码**。

### 第 2 步：注册 Neon（免费数据库）
1. 打开 https://neon.tech ，点 **Sign up**，用刚才的 GitHub 账号登录也行。
2. 创建一个项目（Project），地区随便选。
3. 创建后，找到 **Connection string**（连接字符串），长这样：
   ```
   postgresql://用户名:密码@xxx.neon.tech/数据库名?sslmode=require
   ```
4. **复制保存好这个字符串**，下一步要用。

### 第 3 步：把代码传到 GitHub
1. 在 GitHub 上点右上角 **+** → **New repository**。
2. 仓库名随便起（比如 `game-site`），选 **Public**，点 **Create repository**。
3. 这一步比较技术，**可以找帮你做网站的 AI 助手帮你做**（把代码推上去）。

### 第 4 步：注册 Render 并部署
1. 打开 https://render.com ，点 **Get Started**，用 GitHub 账号登录。
2. 点 **New +** → **Web Service**，选择你的 GitHub 仓库（game-site）。
3. 基本设置（一般会自动填好）：
   - **Build Command**：`pip install -r requirements.txt`
   - **Start Command**：`gunicorn app:app`
4. 在 **Environment Variables（环境变量）** 里加两个：
   - `DATABASE_URL` = 第 2 步复制的那串 Neon 连接字符串
   - `SECRET_KEY` = 随便打一串乱码（比如 `fh73hfg8392jf02`）
   - `ADMIN_NAMES` = 管理员名单，用英文逗号隔开，填上管理员自己的名字
5. 往下拉，选 **Free** 套餐，点 **Create Web Service**。
6. 等 2-3 分钟部署完成，Render 会给你一个网址：
   ```
   https://你的服务名.onrender.com
   ```
   这个就是你的网站网址，别人打开就能用。

## 把本地旧数据导入线上（部署好后运行一次）

线上版的数据库一开始是空的。部署好并拿到 Neon 连接字符串后，运行 `migrate_local.py` 即可把本地 `小游戏站` 里的内容全部搬过去：

```
set DATABASE_URL=postgresql://用户名:密码@xxx.neon.tech/dbname?sslmode=require
python migrate_local.py
```

会导入：站点名称、各月密码、缴费成员、所有内容（含上传的文件本体）、访问记录。重复运行不会重复插入。

## 注意事项（免费版）

- **首次打开会慢**：免费版网站 15 分钟没人用会"睡觉"，下次打开要等 30~60 秒，属正常。
- **网址**：免费版只能用 `xxx.onrender.com` 这种子域名；想用自己买的域名（如 `xxx.com`）需要另外买域名并绑定。
- **文件大小**：单个上传文件不能超过 20MB（小游戏一般够用）。
- **管理员**：在 Render 的 `ADMIN_NAMES` 环境变量里设置管理员名字（代码里不写），输入名字即免密登录。因为管理员免密，这个名单要保密，不要公开。
