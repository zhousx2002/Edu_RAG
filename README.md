# 高校人工智能专业认知与问答平台

项目包含 Flask 后端、网页前端和 RAG 知识库，提供专业问答、院校地图、生源分布和留言功能。

## 本地运行（Windows PowerShell）

安装 Python 3.13 后，从仓库根目录进入 `backend` 并安装依赖。

```powershell
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

首次运行时先联网下载嵌入模型，再使用 `docs/` 下的资料生成本地索引。

```powershell
.\.venv\Scripts\python.exe -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2')"
.\.venv\Scripts\python.exe -c "from rag_core import SimpleRAG; SimpleRAG().build_index('../docs')"
```

按需设置服务密钥。要创建管理员账号 `admin`，在首次启动前设置自选密码。普通用户可通过网页注册。

```powershell
$env:DASHSCOPE_API_KEY = "你的 DashScope API Key"
$env:TIANDITU_SERVER_KEY = "你的天地图服务端 Key"
$env:TIANDITU_BROWSER_KEY = "你的天地图浏览器端 Key"
$env:EDU_RAG_ADMIN_PASSWORD = "你的管理员密码"
.\.venv\Scripts\python.exe app.py
```

打开 [本地首页](http://localhost:5000)。后端会自动创建本地 SQLite 数据库。

## 项目资料

- `frontend/` 包含网页和静态资源。
- `backend/` 包含 Flask API、RAG 实现和 Python 依赖。
- `docs/` 包含构建索引的知识库原文。
- `images/` 和 `ppt/` 包含项目截图和演示文稿。
- 根目录包含安装指南和项目说明文档。
