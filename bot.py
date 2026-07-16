import os
import re
import asyncio
import sqlite3
import unicodedata
from dataclasses import dataclass
from urllib.parse import urljoin

from dotenv import load_dotenv
import aiohttp
from bs4 import BeautifulSoup

load_dotenv()
SOURCE_URL = "https://loalineage.com/?locale=zh-TW"
BASE_URL = "https://loalineage.com"
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")
DB_FILE = os.path.join(os.path.dirname(__file__), "sent_entries.db")

if DISCORD_WEBHOOK_URL is None:
    raise RuntimeError("Please set the DISCORD_WEBHOOK_URL environment variable.")


@dataclass
class BossEntry:
    name: str
    clan: str
    time: str
    href: str


def init_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sent_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            clan TEXT NOT NULL,
            time TEXT NOT NULL,
            href TEXT,
            UNIQUE(name, clan, time)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sync_log (
            id INTEGER PRIMARY KEY,
            is_initialized INTEGER DEFAULT 0,
            last_sync_time TEXT
        )
        """
    )
    cursor = conn.execute("SELECT COUNT(*) FROM sync_log")
    if cursor.fetchone()[0] == 0:
        conn.execute("INSERT INTO sync_log (is_initialized, last_sync_time) VALUES (0, NULL)")
    conn.commit()
    return conn


def is_initialized(conn: sqlite3.Connection) -> bool:
    cursor = conn.execute("SELECT is_initialized FROM sync_log LIMIT 1")
    result = cursor.fetchone()
    return result is not None and result[0] == 1


def mark_as_initialized(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE sync_log SET is_initialized = 1")
    conn.commit()


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\u3000", " ").replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def find_boss_table(soup: BeautifulSoup):
    """尋找頭目討伐表格，支持多種標題（例如「頭目討伐」、「Boss Kills」等）。

    搜尋策略：
    1. 檢查所有 table 是否包含任一關鍵字
    2. 若包含關鍵字，再確認內容中有時間標記（如月份、日、或 Jul 等），以提高準確性
    3. 若找不到則列出前幾個表格的預覽供除錯
    """
    keywords = ["頭目討伐", "Boss Kills", "Boss", "击杀", "討伐", "討伐"]
    time_markers = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "月", "日", ":"]

    for table in soup.find_all("table"):
        table_text = table.get_text(" ", strip=True)
        if any(k in table_text for k in keywords):
            if any(tm in table_text for tm in time_markers):
                return table

    # 次級匹配：若未找到同時包含時間標記的表格，改為只依關鍵字匹配
    for table in soup.find_all("table"):
        table_text = table.get_text(" ", strip=True)
        if any(k in table_text for k in keywords):
            return table

    # 如果還是找不到，打印調試信息
    total_tables = len(soup.find_all('table'))
    print(f"[debug] 找不到頭目討伐表格。頁面中找到 {total_tables} 個表格。")
    for idx, table in enumerate(soup.find_all("table")[:5]):
        preview = table.get_text(" ", strip=True)[:200]
        print(f"[debug] 表格 {idx}: {preview}...")

    return None


def parse_boss_table(html: str) -> list[BossEntry]:
    soup = BeautifulSoup(html, "html.parser")

    target_table = find_boss_table(soup)
    if target_table is None:
        return []

    body = target_table.find("tbody")
    if body is None:
        return []

    entries: list[BossEntry] = []
    for row in body.find_all("tr"):
        cells = row.find_all(["th", "td"])
        if not cells:
            continue

        text_values = [normalize_text(cell.get_text()) for cell in cells]
        if len(text_values) >= 3 and text_values[0] == "頭目":
            continue

        if len(text_values) >= 3 and text_values[0] in {"Boss", "頭目"} and text_values[1] in {"Pledge", "血盟"} and text_values[2] in {"Kill At", "時間"}:
            continue

        if len(text_values) < 3:
            continue

        boss_name = normalize_text(text_values[0])
        boss_clan = normalize_text(text_values[1])
        boss_time = normalize_text(text_values[2])
        href = ""
        boss_link = row.find("a")
        if boss_link and boss_link.has_attr("href"):
            href = normalize_text(boss_link["href"])

        if boss_name:
            entries.append(BossEntry(name=boss_name, clan=boss_clan, time=boss_time, href=href))

    return entries


def make_full_url(href: str) -> str:
    if not href:
        return ""
    return urljoin(BASE_URL, href)


def format_entries_embed(entries: list[BossEntry]) -> dict:
    """格式化為 Discord Embed，頭目名稱呈現為藍色。"""
    if not entries:
        return {
            "content": "未取得任何頭目討伐資料。"
        }

    fields = []
    for entry in entries:
        # 頭目名稱為欄位標題（藍色），其他資訊為描述
        description = f"**血盟:** {entry.clan}\n**時間:** {entry.time}"
        if entry.href:
            description += f"\n[詳情]({make_full_url(entry.href)})"
        fields.append({
            "name": entry.name,
            "value": description,
            "inline": False
        })

    return {
        "embeds": [
            {
                "title": "最新頭目討伐列表",
                "color": 3447003,  # 藍色
                "fields": fields,
                "footer": {
                    "text": f"共 {len(entries)} 個新頭目"
                }
            }
        ]
    }


def format_entries(entries: list[BossEntry]) -> str:
    if not entries:
        return "未取得任何頭目討伐資料。"

    lines = ["**最新頭目討伐列表**"]
    for entry in entries:
        if entry.href:
            lines.append(f"• **{entry.name}** - {entry.clan} - {entry.time} (<{make_full_url(entry.href)}>)")
        else:
            lines.append(f"• **{entry.name}** - {entry.clan} - {entry.time}")

    return "\n".join(lines)


def entry_key(entry: BossEntry) -> tuple[str, str, str]:
    """用名字、血盟、時間作為唯一標識，不用 href（因為 href 可能變化）"""
    return (
        normalize_text(entry.name),
        normalize_text(entry.clan),
        normalize_text(entry.time),
    )


def get_sent_keys(conn: sqlite3.Connection) -> set[tuple[str, str, str]]:
    cursor = conn.execute("SELECT name, clan, time FROM sent_entries")
    return {tuple(row) for row in cursor.fetchall()}


def get_all_sent_entries(conn: sqlite3.Connection) -> list[BossEntry]:
    cursor = conn.execute("SELECT name, clan, time, href FROM sent_entries ORDER BY id")
    rows = cursor.fetchall()
    return [BossEntry(name=row[0], clan=row[1], time=row[2], href=row[3] or "") for row in rows]


def save_sent_entries(conn: sqlite3.Connection, entries: list[BossEntry]) -> None:
    with conn:
        conn.executemany(
            "INSERT OR IGNORE INTO sent_entries (name, clan, time, href) VALUES (?, ?, ?, ?)",
            [
                (
                    normalize_text(entry.name),
                    normalize_text(entry.clan),
                    normalize_text(entry.time),
                    entry.href,
                )
                for entry in entries
            ],
        )


async def send_webhook_message(content: str = None, embed_data: dict = None) -> None:
    """發送 webhook 訊息。支持文字或 embed 格式。"""
    async with aiohttp.ClientSession() as session:
        payload = {}
        if content:
            payload["content"] = content
        if embed_data:
            payload.update(embed_data)
        
        async with session.post(
            DISCORD_WEBHOOK_URL,
            json=payload,
            timeout=15,
        ) as response:
            response.raise_for_status()


async def fetch_boss_data(conn: sqlite3.Connection, is_initial_sync: bool = False) -> None:
    async with aiohttp.ClientSession() as session:
        try:
            async with session.get(SOURCE_URL, timeout=15) as response:
                response.raise_for_status()
                html = await response.text()
        except Exception as error:
            print(f"[error] 無法取得資料：{error}")
            return

    new_entries = parse_boss_table(html)
    if not new_entries:
        print("[warning] 未能解析任何頭目討伐資料。")
        return

    known_keys = get_sent_keys(conn)
    unseen_entries = [entry for entry in new_entries if entry_key(entry) not in known_keys]
    
    if is_initial_sync:
        # 首次同步：發送所有官方資料
        print(f"[info] [初始化同步] 抓取了 {len(new_entries)} 個頭目...")
        save_sent_entries(conn, new_entries)
        embed_data = format_entries_embed(new_entries)
        try:
            await send_webhook_message(embed_data=embed_data)
            mark_as_initialized(conn)
            print("[info] 首次同步完成。")
        except Exception as error:
            print(f"[error] 無法發送 Discord Webhook：{error}")
        return
    
    print(f"[info] 抓取了 {len(new_entries)} 個頭目，其中 {len(unseen_entries)} 個為新資料。")
    
    if not unseen_entries:
        print("[info] 沒有新的頭目資料，略過發送。")
        return

    save_sent_entries(conn, unseen_entries)
    embed_data = format_entries_embed(unseen_entries)
    print(f"[info] 發送 {len(unseen_entries)} 個新頭目...")

    try:
        await send_webhook_message(embed_data=embed_data)
    except Exception as error:
        print(f"[error] 無法發送 Discord Webhook：{error}")


async def main() -> None:
    conn = init_db()
    print("啟動 Discord Webhook 抓取器...")
    # 程式重啟時，不會重新發送資料庫中已存在的舊條目。
    if not is_initialized(conn):
        if get_sent_keys(conn):
            print("[info] 已經有儲存的條目，啟動時不會重新發送，直接進入新資料監控。")
            mark_as_initialized(conn)
        else:
            print("[info] 偵測到是第一次啟動且無資料，執行初始化同步...")
            await fetch_boss_data(conn, is_initial_sync=True)
            await asyncio.sleep(2)

    # 之後只監控新數據
    print("[info] 開始監控新資料...")
    while True:
        await fetch_boss_data(conn, is_initial_sync=False)
        await asyncio.sleep(5)


if __name__ == "__main__":
    asyncio.run(main())
