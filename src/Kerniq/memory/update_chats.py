"""Обновляет state/ui_chats.json: добавляет временные метки и сортирует чаты."""
import json
import time
from pathlib import Path

state_dir = Path("state")
chats_file = state_dir / "ui_chats.json"

if not chats_file.exists():
    print("ui_chats.json not found")
    exit(1)

data = json.loads(chats_file.read_text(encoding="utf-8"))
chats = data.get("chats", [])
now = time.time()

updated = 0
for chat in chats:
    chat_id = chat.get("id", "")
    # Проверяем, есть ли чат в chat_log
    chat_log_file = state_dir / "chats" / f"{chat_id}.json"
    if chat_log_file.exists():
        try:
            log_data = json.loads(chat_log_file.read_text(encoding="utf-8"))
            # Копируем временные метки из chat_log
            if "created_at" in log_data:
                chat["created_at"] = log_data["created_at"]
            if "last_used_at" in log_data:
                chat["last_used_at"] = log_data["last_used_at"]
            if "finished_at" in log_data:
                chat["finished_at"] = log_data["finished_at"]
            if "summary" in log_data:
                chat["summary"] = log_data["summary"]
            if "title" in log_data and not chat.get("title"):
                chat["title"] = log_data.get("title", chat.get("title", ""))
            updated += 1
        except Exception:
            pass
    # Если меток нет, ставим текущие
    if "created_at" not in chat:
        chat["created_at"] = now
    if "last_used_at" not in chat:
        chat["last_used_at"] = now
    if "finished_at" not in chat:
        chat["finished_at"] = 0.0
    if "summary" not in chat:
        chat["summary"] = ""

# Сортируем по last_used_at (новые сверху)
chats.sort(key=lambda c: c.get("last_used_at", 0), reverse=True)

data["chats"] = chats
chats_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"Updated {updated} chats with timestamps from chat_log")
print(f"Total chats: {len(chats)}")
