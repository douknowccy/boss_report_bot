# Discord 頭目討伐機器人

這個機器人每 5 秒請求 `https://loalineage.com/`，從回傳 HTML 中抓取包含關鍵字 `頭目討伐` 的表格，並將表格中的每個 `<tr>` 內容保存起來。

## 準備
1. 建立 Discord Webhook，取得 `DISCORD_WEBHOOK_URL`。
2. 將這個資料夾設為工作目錄。

## 安裝
```bash
def find_boss_table(soup: BeautifulSoup):
    """尋找頭目討伐表格，支持多種標題變化（頭目討伐、Boss Kills、Boss 等）。"""
    keywords = ["頭目討伐", "Boss Kills", "Boss", "击杀", "讨伐"]
    
    for table in soup.find_all("table"):
        table_text = table.get_text(" ", strip=True)
        # 檢查是否包含任何關鍵字
        if any(keyword in table_text for keyword in keywords):
            # 再檢查是否包含時間戳（如 "Jul", "月", "日" 等），確保是頭目表格
            if any(time_marker in table_text for time_marker in ["Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "月", "日", "時"]):
                return table
    
    # 如果還是找不到，打印調試信息
    print(f"[debug] 找不到頭目討伐表格。頁面中找到 {len(soup.find_all('table'))} 個表格。")
    for idx, table in enumerate(soup.find_all("table")[:5]):
        preview = table.get_text(" ", strip=True)[:150]
        print(f"[debug] 表格 {idx}: {preview}...")
    
    return None
```

## 環境變數
建立 `.env` 或直接在系統環境變數設定：

```env
DISCORD_WEBHOOK_URL=你的 Discord Webhook URL
```

## 執行
```bash
python bot.py
```

## 功能
- 每 5 秒自動抓取 `https://loalineage.com/`
- 找到 `頭目討伐` 表格後，解析每一列資料
- 只發送尚未發送過的新條目
- 使用 Discord Webhook 直接發送通知
- 使用 SQLite 持久化已發送記錄，避免重啟後重複發送
