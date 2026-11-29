# EzChat

## 啟動
```
pip install -r requirements.txt
python app.py
```
開啟 http://127.0.0.1:5000/register 註冊。系統管理員：`python make_admin.py 帳號`

## 沿用舊資料
先備份，再把舊的 `starchat.db` 放到本資料夾（**要在第一次啟動前**）。啟動時會複製成 `ezchat.db` 並升級，原檔不變。
舊帳號都會加入「EzChat 大廳」，舊頻道也歸在這裡。若已經啟動過，先刪除空的 `ezchat.db`。

## 功能與權限
- 三個公開伺服器，頻道配置各不相同；大廳自動加入，其他按頂部「＋」加入。
- 自建伺服器：選範本，用邀請碼邀人；擁有者可在「⋯」增刪頻道，點成員可移出並封鎖（目前沒有解除封鎖介面）。
- 公開伺服器由系統管理員管理；全站禁言也只有系統管理員能操作。

## 設定（環境變數）
- `EZCHAT_HOST`：預設 `127.0.0.1`。區網測試可設 `0.0.0.0`，僅限可信任網路。
- `EZCHAT_SECRET_KEY`：未設定時自動產生 `.ezchat_secret`。

其他電腦用 `http://區網IP` 連線時，瀏覽器會禁止麥克風；語音需要 localhost 或 HTTPS。
本版仍使用開發伺服器，公開部署前需要正式的 WSGI 伺服器與 HTTPS。登入有效 12 小時，重啟伺服器需重新登入。

## 測試
`python test_ezchat.py`
