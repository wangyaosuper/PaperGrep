#!/usr/bin/env python3
"""备份 db/papergrep.db 到 db_backup 目录，命名为 papergrep@date.time.db"""

import os
import shutil
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "db", "papergrep.db")
BACKUP_DIR = os.path.join(BASE_DIR, "db_backup")


def main():
    if not os.path.exists(DB_PATH):
        raise SystemExit(f"数据库文件不存在: {DB_PATH}")

    os.makedirs(BACKUP_DIR, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d.%H%M%S")
    backup_path = os.path.join(BACKUP_DIR, f"papergrep@{timestamp}.db")

    shutil.copy2(DB_PATH, backup_path)
    print(f"已备份: {backup_path}")


if __name__ == "__main__":
    main()
