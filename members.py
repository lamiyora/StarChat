from contextlib import closing
from datetime import datetime

from flask import request
from flask_socketio import disconnect

from database import get_db


def register_member_events(
    socketio,
    active_logins,
    chat_connections,
    state_lock
):

    online_users = {}


    def get_online_count():

        return len(online_users)


    def get_members():

        with closing(get_db()) as conn:

            users = conn.execute("""
                SELECT id, nickname, role, status
                FROM users
                ORDER BY nickname COLLATE NOCASE
            """).fetchall()

        members = []

        for user in users:

            user_id = user["id"]

            members.append({
                "id": user_id,
                "nickname": user["nickname"],
                "role": user["role"], "status": user["status"],
                "online": user_id in online_users
            })

        return members


    def broadcast_members(to=None):

        members = get_members()

        online_count = sum(
            1 for member in members
            if member["online"]
        )

        data = {
            "members": members,
            "online_count": online_count,
            "offline_count": (
                len(members) - online_count
            ),
            "total_count": len(members)
        }

        socketio.emit(
            "member_list",
            data,
            to=to,
            namespace="/"
        )

        socketio.emit(
            "online_count",
            {
                "count": online_count
            },
            to=to,
            namespace="/"
        )


    def system_notification(event, nickname):

        now = datetime.now().strftime("%H:%M:%S")

        if event == "user_joined":
            message = f"{nickname} 已加入聊天室"

        else:
            message = f"{nickname} 已離開聊天室"

        socketio.emit(
            event,
            {
                "nickname": nickname,
                "message": message,
                "time": now
            },
            namespace="/"
        )


    @socketio.on("connect")
    def handle_connect(auth_data=None):

        token = auth_data.get("token") if isinstance(auth_data, dict) else None
        if not isinstance(token, str):
            return False

        sid = request.sid

        with state_lock:

            user = active_logins.get(token)

            if not user:
                return False

            user_id = user["user_id"]
            nickname = user["nickname"]

            first_connection = (
                user_id not in online_users
            )

            if first_connection:

                online_users[user_id] = {
                    "nickname": nickname,
                    "sids": set()
                }

            online_users[user_id]["sids"].add(sid)

            chat_connections[sid] = token
            from flask import current_app
            current_app.extensions["feature_enter"](sid, 1)

            print(
                f"[上線] {nickname} "
                f"SID: {sid}"
            )

            if first_connection:

                system_notification(
                    "user_joined",
                    nickname
                )

            broadcast_members()

            print(
                f"[線上人數] "
                f"{get_online_count()}"
            )


    @socketio.on("disconnect")
    def handle_disconnect(reason=None):

        sid = request.sid

        with state_lock:

            from flask import current_app
            current_app.extensions["feature_cleanup"](sid)
            chat_connections.pop(sid, None)

            target_id = None
            nickname = None

            for user_id, user in online_users.items():

                if sid in user["sids"]:

                    user["sids"].discard(sid)

                    nickname = user["nickname"]

                    if not user["sids"]:
                        target_id = user_id

                    break

            if target_id is not None:

                online_users.pop(target_id, None)

                print(f"[離線] {nickname}")

                system_notification(
                    "user_left",
                    nickname
                )

            broadcast_members()

            print(
                f"[線上人數] "
                f"{get_online_count()}"
            )


    @socketio.on("request_members")
    def request_members(data=None):

        sid = request.sid

        with state_lock:

            token = chat_connections.get(sid)

            if token not in active_logins:

                disconnect()

                return

            broadcast_members(to=sid)


    def refresh_members():

        with state_lock:
            broadcast_members()


    return refresh_members
