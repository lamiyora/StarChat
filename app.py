import os

from flask import Flask, render_template
from flask_socketio import SocketIO

from auth import auth
from chat import install
from database import init_db, secret_key
from social import install_social

init_db()
app = Flask(__name__)
app.config["SECRET_KEY"] = secret_key()
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024

# 不設定 cors_allowed_origins：預設只接受同來源
socketio = SocketIO(app, async_mode="threading")
app.extensions["socketio"] = socketio
app.register_blueprint(auth)
install(app, socketio)
install_social(socketio)


@app.route("/")
def index():
    return render_template("index.html")


if __name__ == "__main__":
    host = os.environ.get("EZCHAT_HOST", "127.0.0.1")
    print("EzChat 啟動：http://127.0.0.1:5000/login")
    # allow_unsafe_werkzeug 僅供本機／可信任區網的開發使用
    socketio.run(app, host=host, port=5000, debug=False, allow_unsafe_werkzeug=True)
