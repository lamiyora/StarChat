# 這是第一版後端，負責：
# 1. 提供聊天室網頁。
# 2. 接收使用者傳送的訊息。
# 3. 檢查暱稱和訊息內容。
# 4. 將訊息廣播給所有連線中的使用者。

from flask import Flask, render_template
from flask_socketio import SocketIO, emit

app = Flask(__name__)
app.config["SECRET_KEY"] = "starry-chat-dev-key"

socketio = SocketIO(app, cors_allowed_origins="*")


# ==============================
# 提供聊天室首頁
# ==============================

@app.route("/")
def index():
    return render_template("index.html")


# ==============================
# 使用者連線
# ==============================

@socketio.on("connect")
def handle_connect():
    print(f"[連線] SID: {__import__('flask').request.sid}")


# ==============================
# 使用者離線
# ==============================

@socketio.on("disconnect")
def handle_disconnect():
    print(f"[離線] SID: {__import__('flask').request.sid}")


# ==============================
# 接收聊天訊息並廣播
# ==============================

@socketio.on("chat_message")
def handle_chat_message(data):

    if not isinstance(data, dict):
        return

    username = str(data.get("username", "Guest")).strip()
    message = str(data.get("message", "")).strip()

    if not username or not message:
        return

    if len(username) > 20 or len(message) > 1000:
        return

    print(f"[訊息] {username}: {message}")

    emit(
        "chat_message",
        {
            "username": username,
            "message": message
        },
        broadcast=True
    )


# ==============================
# 啟動伺服器
# ==============================

if __name__ == "__main__":
    print("星夜聊天室伺服器啟動中...")
    socketio.run(
        app,
        host="0.0.0.0",
        port=5000,
        debug=True
    )
