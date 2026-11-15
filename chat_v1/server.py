
import socket
import threading
from datetime import datetime

HOST = "0.0.0.0"
PORT = 5000

clients = {}
clients_lock = threading.Lock()


def get_time():
    return datetime.now().strftime("%H:%M:%S")


def broadcast(message, sender=None):
    """將訊息傳送給所有已連線的 Client。"""

    data = (message + "\n").encode("utf-8")

    with clients_lock:
        current_clients = list(clients.keys())

    for client_socket in current_clients:
        try:
            client_socket.sendall(data)
        except OSError:
            # 發送失敗時，交由該 Client 的處理 Thread 清理
            pass


def handle_client(client_socket, address, thread_number):
    """每個 Client 都由獨立 Thread 處理。"""

    username = None

    try:
        # 接收使用者名稱
        username = client_socket.makefile("r", encoding="utf-8").readline().strip()

        if not username:
            return

        with clients_lock:
            clients[client_socket] = username

        print(
            f"[{get_time()}] Thread #{thread_number} "
            f"{username} ({address}) 已加入聊天室"
        )

        broadcast(f"[系統] {username} 加入聊天室")

        # 持續接收訊息
        reader = client_socket.makefile("r", encoding="utf-8")

        while True:
            message = reader.readline()

            if not message:
                break

            message = message.rstrip("\r\n")

            if not message:
                continue

            formatted_message = (
                f"[{get_time()}] {username}: {message}"
            )

            print(formatted_message)

            # 廣播給所有使用者
            broadcast(formatted_message)

    except (ConnectionResetError, OSError):
        pass

    finally:
        # 使用者離線時清理資料
        with clients_lock:
            if client_socket in clients:
                del clients[client_socket]

        if username:
            print(
                f"[{get_time()}] Thread #{thread_number} "
                f"{username} 已離開聊天室"
            )

            broadcast(f"[系統] {username} 離開聊天室")

        client_socket.close()


def start_server():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)

    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

    server.bind((HOST, PORT))
    server.listen()

    print("=" * 45)
    print("       星夜聊天室 Server")
    print("=" * 45)
    print(f"Server 啟動成功！")
    print(f"監聽位置：{HOST}:{PORT}")
    print("等待 Client 連線中...\n")

    thread_counter = 0

    try:
        while True:
            client_socket, address = server.accept()

            thread_counter += 1

            print(
                f"[連線] 收到來自 {address} 的連線"
            )

            thread = threading.Thread(
                target=handle_client,
                args=(client_socket, address, thread_counter),
                daemon=True
            )

            thread.start()

    except KeyboardInterrupt:
        print("\nServer 正在關閉...")

    finally:
        server.close()


if __name__ == "__main__":
    start_server()
