# 台股樂活五線譜・樂活通道・週KD 與回測系統

整合台股（上市櫃個股與 ETF）的**樂活五線譜（多週期自動計算）**、**樂活通道（週線 3 線 4 位階）**、**週 KD**、**多週期共振判斷**、**無未來函數滾動回測**，以及 **每日 13:00 全市場 ETF + 市值前 300 大掃描與 Telegram Bot 手機推播**。

---

## 一、 本機執行方式

```bash
pip install -r requirements.txt
streamlit run app.py
```

手動執行一次全市場掃描（產出 `data/latest_scan.json`）：

```bash
python -m src.scanner --top-n 300
```

---

## 二、 免費雲端部署與每天 13:00 Telegram 推播設定指南

### 步驟 1：建立 Telegram Bot 與取得 Chat ID（約 2 分鐘，完全免費）

1. 在 Telegram 搜尋 **`@BotFather`**，點擊「開始 (Start)」。
2. 輸入 `/newbot`，依照指示為你的機器人取一個名稱與結尾為 `bot` 的帳號（例如 `my_lohas_stock_bot`）。
3. `@BotFather` 會給你一串 **`TELEGRAM_BOT_TOKEN`**（格式像 `123456789:ABCdef...`），請先複製起來。
4. **重要**：在 Telegram 搜尋你剛剛建立的機器人並點擊「開始 (Start)」，隨便傳一句 `hi` 給它。
5. 接著在 Telegram 搜尋 **`@userinfobot`**（或用瀏覽器開啟 `https://api.telegram.org/bot<你的TOKEN>/getUpdates`），取得你的 **`TELEGRAM_CHAT_ID`**（一串純數字，例如 `987654321`）。

---

### 步驟 2：上傳專案至 GitHub 並開啟每日 13:00 自動排程

1. 在 GitHub 建立一個新的 Repository（公開或私有皆可），將本專案程式碼推送上去。
2. 進入該 GitHub Repository 的 **Settings → Secrets and variables → Actions → New repository secret**，新增以下 Secrets：
   - `TELEGRAM_BOT_TOKEN`：貼上步驟 1 取得的 Bot Token
   - `TELEGRAM_CHAT_ID`：貼上步驟 1 取得的 Chat ID
   - `DASHBOARD_URL`（選填）：等步驟 3 部署好 Streamlit 網址後貼上，推播訊息底部就會附上直達連結。
3. 進入 GitHub Repository 的 **Actions** 分頁，點選「**台股樂活五線譜每日掃描與通知**」，可先按 **Run workflow** 立即測試一次，確認手機 Telegram 是否收到推播！

> **排程說明（[.github/workflows/daily_scan.yml](.github/workflows/daily_scan.yml)）**：
> - **週一至週五 13:00（台灣時間）**：執行盤中掃描（全市場 ETF + 市值前 300 大）並發送 Telegram 推播。
> - **週一至週五 14:30（台灣時間）**：收盤後再自動更新一次 `data/latest_scan.json` 並存回 Repository（不重複推播打擾）。

---

### 步驟 3：免費部署網頁儀表板至 Streamlit Community Cloud（手機/電腦隨時查詢）

1. 前往 [share.streamlit.io](https://share.streamlit.io/) 使用 GitHub 帳號登入。
2. 點擊 **New app**，選擇你剛才上傳的 Repository，Main file path 填 `app.py`，按下 **Deploy**。
3. 約 1~2 分鐘後即可獲得專屬網址（手機可「加入主畫面」當作 App 使用）。
4. 將該網址填回 GitHub Secrets 的 `DASHBOARD_URL`，之後每天 13:00 Telegram 通知底部就會直接附帶網頁連結！
