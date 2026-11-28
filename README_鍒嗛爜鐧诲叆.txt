星夜聊天室：同瀏覽器分頁獨立登入版

1. 停止原本的 app.py。
2. 備份原專案。將本 ZIP 內 StarChat 資料夾的內容覆蓋至原專案（保留原本 starchat.db 與 .secret_key）。
3. 在專案目錄執行 pip install -r requirements.txt，然後 python app.py。
4. 在 Chrome 的兩個新分頁分別輸入 http://127.0.0.1:5000/login，登入不同帳號。
5. A 登出後確認 B 仍可聊天、重新整理後仍維持登入。
6. 選用：python test_tab_sessions.py 進行後端自動測試（使用臨時資料庫，不改動正式帳號）。

修改：app.py、auth.py、members.py、templates/index.html、templates/login.html。
每次登入使用獨立隨機 Token，分頁以 sessionStorage 保留，Socket.IO 使用 auth 傳遞。Cookie 僅保留 CSRF 防護，不再保存登入身分。
Token 儲存於伺服器記憶體，重啟後須重新登入。複製現有分頁可能複製 sessionStorage，請用新分頁直接開 /login 登入新帳號。
本 ZIP 不含原始資料庫、密鑰、Git 歷史及舊備份/安裝腳本，避免帳號資料或舊程式覆寫。新目錄執行時會自動建立空資料庫。
本次 Python 與 JavaScript 語法檢查通過；環境缺少 Flask-SocketIO，未執行後端整合或瀏覽器實測。
僅供本機或可信任開發環境使用；公開部署需 HTTPS、Token 到期與清理等額外安全措施。
