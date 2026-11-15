
import socket
import threading

HOST = "127.0.0.1"
PORT = 5000


def receive_messages(client_socket):
    """獨立 Thread：持續接收 Server 訊息。"""

    try:
        reader = client_socket.makefile("r", encoding="utf-8")

        while True:
            message = reader.readline()

            if not message:
                print("\n[系統] 已與 Server 中斷連線")
                break

            print(message.rstrip("\r\n"))

    except (ConnectionResetError, OSError):
        print("\n[系統] 連線已中斷")


def start_client():
    client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)

    try:
        client.connect((HOST, PORT))

        print("=" * 40)
        print("       星夜聊天室 Client")
        print("=" * 40)

        username = input("請輸入你的使用者名稱：").strip()

        if not username:
            username = "Guest"

        # 將使用者名稱傳給 Server
        client.sendall((username + "\n").encode("utf-8"))

        print("\n已成功連線聊天室！")
        print("輸入訊息即可傳送，輸入 /quit 離開。")
        print("-" * 40)

        # 建立接收訊息的 Thread
        receive_thread = threading.Thread(
            target=receive_messages,
            args=(client,),
            daemon=True
        )

        receive_thread.start()

        # 主 Thread 負責輸入訊息
        while True:
            message = input()

            if message.lower() == "/quit":
                print("正在離開聊天室...")
                break

            if not message.strip():
                continue

            client.sendall(
                (message + "\n").encode("utf-8")
            )

    except ConnectionRefusedError:
        print("[錯誤] 無法連接 Server，請確認 Server 是否啟動。")

    except KeyboardInterrupt:
        print("\n正在離開聊天室...")

    except OSError as error:
        print(f"[錯誤] {error}")

    finally:
        client.close()


if __name__ == "__main__":
    start_client()
