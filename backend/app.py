from flask import Flask, request, jsonify, render_template, send_from_directory
from flask_cors import CORS
import sqlite3
import hashlib
import secrets
import os
import requests
from rag_core import SimpleRAG

app = Flask(__name__, static_folder='../frontend', static_url_path='', template_folder='../frontend')
CORS(app)  # 允许跨域
geocode_cache = {}
# 初始化RAG引擎
rag = SimpleRAG()
if os.path.exists("rag_index.pkl"):
    rag.load_index()
else:
    print("错误：请先运行 python rag_core.py 构建索引！")
    exit(1)

# ==================== 数据库初始化 ====================
def init_db():
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    # 用户表
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE,
        password TEXT,
        role TEXT,
        email TEXT NOT NULL UNIQUE,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    # 问答日志表
    c.execute('''CREATE TABLE IF NOT EXISTS qa_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        question TEXT,
        answer TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    # 用户高考成绩表
    c.execute('''CREATE TABLE IF NOT EXISTS user_scores (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER UNIQUE NOT NULL,
        score TEXT,
        region TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id)
    )''')
    # 留言板表
    c.execute('''CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        username TEXT NOT NULL,
        message TEXT NOT NULL,
        reply TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        replied_at TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id)
    )''')
    # 生源分布表
    c.execute('''CREATE TABLE IF NOT EXISTS admissions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        province TEXT UNIQUE NOT NULL,
        count INTEGER NOT NULL,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    # 添加 low_score 和 high_score 列
    c.execute("PRAGMA table_info(admissions)")
    columns = [col[1] for col in c.fetchall()]
    if 'low_score' not in columns:
        c.execute("ALTER TABLE admissions ADD COLUMN low_score INTEGER DEFAULT 0")
    if 'high_score' not in columns:
        c.execute("ALTER TABLE admissions ADD COLUMN high_score INTEGER DEFAULT 0")
    
    admin_password = os.environ.get("EDU_RAG_ADMIN_PASSWORD")
    if admin_password:
        admin_hash = hashlib.sha256(admin_password.encode()).hexdigest()
        c.execute(
            "INSERT OR IGNORE INTO users (username, password, role, email) VALUES (?, ?, ?, ?)",
            ("admin", admin_hash, "admin", "admin@system.com"),
        )
    conn.commit()
    conn.close()

init_db()

# ==================== API接口 ====================
@app.route('/')
def index():
    """首页 - 用户端问答界面"""
    return send_from_directory('../frontend', 'index.html')

@app.route('/admin')
def admin():
    """管理后台"""
    return send_from_directory('../frontend', 'admin.html')

@app.route('/api/login', methods=['POST'])
def login():
    data = request.get_json()
    username = data.get('username')
    password = data.get('password')
    if not username or not password:
        return jsonify({"success": False, "message": "用户名密码不能为空"})
    
    pwd_hash = hashlib.sha256(password.encode()).hexdigest()
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    c.execute("SELECT id, role FROM users WHERE username=? AND password=?", (username, pwd_hash))
    user = c.fetchone()
    conn.close()
    
    if user:
        token = secrets.token_hex(16) 
        return jsonify({
            "success": True,
            "token": token,
            "role": user[1],
            "user_id":user[0],
            "message": "登录成功"
        })
    else:
        return jsonify({"success": False, "message": "用户名或密码错误"})

@app.route('/api/ask', methods=['POST'])
def ask():
    data = request.get_json()
    question = data.get('question', '')
    user_id = data.get('user_id', 1)  # 临时默认用户ID为1
    
    if not question:
        return jsonify({"success": False, "answer": "问题不能为空"})
    
    # 调用RAG获取答案
    answer = rag.answer(question)
    
    # 记录日志
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    c.execute("INSERT INTO qa_logs (user_id, question, answer) VALUES (?, ?, ?)",
              (user_id, question, answer))
    conn.commit()
    conn.close()
    
    return jsonify({"success": True, "answer": answer})

@app.route('/api/admin/stats', methods=['GET'])
def admin_stats():
    # 简单统计
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM qa_logs")
    total_qa = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM users WHERE role='user'")
    user_count = c.fetchone()[0]
    conn.close()
    return jsonify({"total_qa": total_qa, "user_count": user_count})

@app.route('/api/admin/logs', methods=['GET'])
def admin_logs():
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    c.execute("SELECT id, question, answer, created_at FROM qa_logs ORDER BY created_at DESC LIMIT 50")
    logs = c.fetchall()
    conn.close()
    log_list = [{"id": row[0], "question": row[1], "answer": row[2][:200], "time": row[3]} for row in logs]
    return jsonify(log_list)

@app.route('/api/change_password', methods=['POST'])
def change_password():
    data = request.get_json()
    username = data.get('username')
    old_password = data.get('old_password')
    new_password = data.get('new_password')
    
    if not username or not old_password or not new_password:
        return jsonify({"success": False, "message": "参数不完整"})
    
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    old_hash = hashlib.sha256(old_password.encode()).hexdigest()
    c.execute("SELECT id FROM users WHERE username=? AND password=?", (username, old_hash))
    user = c.fetchone()
    if not user:
        conn.close()
        return jsonify({"success": False, "message": "原密码错误"})
    
    new_hash = hashlib.sha256(new_password.encode()).hexdigest()
    c.execute("UPDATE users SET password=? WHERE username=?", (new_hash, username))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "密码修改成功"})

@app.route('/api/register', methods=['POST'])
def register():
    data = request.get_json()
    username = data.get('username')
    password = data.get('password')
    email = data.get('email')
    
    # 验证必填字段
    if not username or not password:
        return jsonify({"success": False, "message": "用户名和密码不能为空"})
    if not email:
        return jsonify({"success": False, "message": "邮箱不能为空"})
    
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    
    # 检查用户名是否已存在
    c.execute("SELECT id FROM users WHERE username=?", (username,))
    if c.fetchone():
        conn.close()
        return jsonify({"success": False, "message": "用户名已存在"})
    
    # 检查邮箱是否已存在
    c.execute("SELECT id FROM users WHERE email=?", (email,))
    if c.fetchone():
        conn.close()
        return jsonify({"success": False, "message": "邮箱已被注册"})
    
    pwd_hash = hashlib.sha256(password.encode()).hexdigest()
    c.execute("INSERT INTO users (username, password, role, email) VALUES (?, ?, ?, ?)",
              (username, pwd_hash, 'user', email))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "注册成功，请登录"})

@app.route('/api/reset_password', methods=['POST'])
def reset_password():
    data = request.get_json()
    email = data.get('email')
    new_password = data.get('new_password')
    
    if not email or not new_password:
        return jsonify({"success": False, "message": "邮箱和新密码不能为空"})
    
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    # 根据邮箱查找用户
    c.execute("SELECT id FROM users WHERE email=?", (email,))
    user = c.fetchone()
    if not user:
        conn.close()
        return jsonify({"success": False, "message": "邮箱不存在"})
    
    new_hash = hashlib.sha256(new_password.encode()).hexdigest()
    c.execute("UPDATE users SET password=? WHERE email=?", (new_hash, email))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "密码重置成功，请登录"})
    
@app.route('/map.html')
def map_page():
    return render_template('map.html', tianditu_browser_key=os.environ.get('TIANDITU_BROWSER_KEY', ''))


@app.route('/api/geocode', methods=['POST'])
def geocode():
    data = request.get_json()
    address = data.get('address')
    if not address:
        return jsonify({"success": False, "message": "地址参数缺失"}), 400
    
    # 检查缓存
    if address in geocode_cache:
        print(f"[CACHE] Hit for {address}")
        return jsonify(geocode_cache[address])
    
    tianditu_server_key = os.environ.get("TIANDITU_SERVER_KEY")
    if not tianditu_server_key:
        return jsonify({"success": False, "message": "请配置 TIANDITU_SERVER_KEY"}), 503
    params = {
        'ds': f'{{"keyWord":"{address}"}}',
        'tk': tianditu_server_key,
        'type': 'geocode'
    }
    geocode_url = 'https://api.tianditu.gov.cn/geocoder'
    try:
        resp = requests.get(geocode_url, params=params, timeout=10)
        resp.raise_for_status()
        result = resp.json()
        # 存入缓存
        geocode_cache[address] = result
        print(f"[DEBUG] Geocode result for {address}: {result}")
        return jsonify(result)
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500    
#保存成绩接口    
@app.route('/api/save_score', methods=['POST'])
def save_score():
    data = request.get_json()
    user_id = data.get('user_id')
    score = data.get('score')
    region = data.get('region')
    
    if not user_id or not score or not region:
        return jsonify({"success": False, "message": "参数不完整"})
    
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    c.execute('''INSERT OR REPLACE INTO user_scores (user_id, score, region, updated_at)
                 VALUES (?, ?, ?, CURRENT_TIMESTAMP)''', (user_id, score, region))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "成绩已保存"})
#个人中心获取成绩接口
@app.route('/api/get_score', methods=['GET'])
def get_score():
    user_id = request.args.get('user_id')
    if not user_id:
        return jsonify({"success": False, "message": "缺少用户ID"})
    
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    c.execute("SELECT score, region FROM user_scores WHERE user_id=?", (user_id,))
    row = c.fetchone()
    conn.close()
    if row:
        return jsonify({"success": True, "score": row[0], "region": row[1]})
    else:
        return jsonify({"success": True, "score": None, "region": None})

# ---------- 生源分布 API ----------
@app.route('/api/admissions', methods=['GET'])
def get_admissions():
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    c.execute("SELECT province, count, low_score, high_score FROM admissions ORDER BY province")
    rows = c.fetchall()
    conn.close()
    data = [{"province": row[0], "count": row[1], "low_score": row[2], "high_score": row[3]} for row in rows]
    return jsonify({"success": True, "data": data})

@app.route('/api/admissions', methods=['POST'])
def upsert_admission():
    data = request.get_json()
    province = data.get('province')
    count = data.get('count')
    low_score = data.get('low_score', 0)
    high_score = data.get('high_score', 0)
    user_id = data.get('user_id')
    
    # 权限验证
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    c.execute("SELECT role FROM users WHERE id=?", (user_id,))
    user = c.fetchone()
    if not user or user[0] != 'admin':
        conn.close()
        return jsonify({"success": False, "message": "无权限"}), 403
    
    if not province or count is None:
        return jsonify({"success": False, "message": "参数不完整"})
    
    c.execute("""INSERT OR REPLACE INTO admissions (province, count, low_score, high_score, updated_at)
                 VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)""",
              (province, count, low_score, high_score))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "保存成功"})

@app.route('/api/admissions/<province>', methods=['DELETE'])
def delete_admission(province):
    data = request.get_json() or {}
    user_id = data.get('user_id')
    
    # 权限验证：仅管理员可操作
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    c.execute("SELECT role FROM users WHERE id=?", (user_id,))
    user = c.fetchone()
    if not user or user[0] != 'admin':
        conn.close()
        return jsonify({"success": False, "message": "无权限"}), 403
    
    c.execute("DELETE FROM admissions WHERE province=?", (province,))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "删除成功"})

# ========== 留言板 API ==========
@app.route('/api/messages', methods=['GET'])
def get_messages():
    """获取留言列表（普通用户只看自己的，管理员看全部）"""
    user_id = request.args.get('user_id')
    if not user_id:
        return jsonify({"success": False, "message": "缺少用户ID"}), 400
    
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    # 获取用户角色
    c.execute("SELECT role FROM users WHERE id=?", (user_id,))
    user = c.fetchone()
    if not user:
        conn.close()
        return jsonify({"success": False, "message": "用户不存在"}), 404
    
    if user[0] == 'admin':
        # 管理员查看所有留言，连带用户信息
        c.execute('''SELECT m.id, m.user_id, u.username, m.message, m.reply, m.created_at, m.replied_at
                     FROM messages m JOIN users u ON m.user_id = u.id
                     ORDER BY m.created_at DESC''')
        rows = c.fetchall()
        data = [{
            "id": row[0], "user_id": row[1], "username": row[2],
            "message": row[3], "reply": row[4] or "",
            "created_at": row[5], "replied_at": row[6]
        } for row in rows]
    else:
        # 普通用户只看自己的留言
        c.execute('''SELECT id, message, reply, created_at, replied_at
                     FROM messages WHERE user_id=? ORDER BY created_at DESC''', (user_id,))
        rows = c.fetchall()
        data = [{
            "id": row[0], "message": row[1], "reply": row[2] or "",
            "created_at": row[3], "replied_at": row[4]
        } for row in rows]
    conn.close()
    return jsonify({"success": True, "data": data})

@app.route('/api/messages', methods=['POST'])
def add_message():
    """用户提交留言"""
    data = request.get_json()
    user_id = data.get('user_id')
    message = data.get('message', '').strip()
    if not user_id or not message:
        return jsonify({"success": False, "message": "参数不完整"}), 400
    
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    # 获取用户名
    c.execute("SELECT username FROM users WHERE id=?", (user_id,))
    user = c.fetchone()
    if not user:
        conn.close()
        return jsonify({"success": False, "message": "用户不存在"}), 404
    username = user[0]
    c.execute("INSERT INTO messages (user_id, username, message) VALUES (?, ?, ?)",
              (user_id, username, message))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "留言成功"})

@app.route('/api/messages/<int:msg_id>', methods=['PUT'])
def reply_message(msg_id):
    """管理员回复留言"""
    data = request.get_json()
    user_id = data.get('user_id')
    reply = data.get('reply', '').strip()
    if not user_id or not reply:
        return jsonify({"success": False, "message": "参数不完整"}), 400
    
    conn = sqlite3.connect("qa_system.db")
    c = conn.cursor()
    # 验证管理员权限
    c.execute("SELECT role FROM users WHERE id=?", (user_id,))
    user = c.fetchone()
    if not user or user[0] != 'admin':
        conn.close()
        return jsonify({"success": False, "message": "无权限"}), 403
    
    c.execute("UPDATE messages SET reply=?, replied_at=CURRENT_TIMESTAMP WHERE id=?", (reply, msg_id))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "回复成功"})
if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)