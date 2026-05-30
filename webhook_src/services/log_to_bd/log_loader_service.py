# -*- coding: utf-8 -*-
"""
Сервис инкрементальной загрузки логов из папок в БД.
Все логи пишутся в одну таблицу kaitenhr.logs (колонка log_dir — папка/сервис).
Догружаются только новые строки (по last_size файла). Параллельная обработка + пакетная вставка.
"""
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from loguru import logger

# корень проекта для импорта core/bd
_CURRENT_DIR = Path(__file__).resolve().parent
_ROOT_DIR = _CURRENT_DIR.parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from bd.connection import ConnectionPG_sync

SCHEMA = "kaitenhr"
STATE_TABLE = "log_to_bd_state"
LOG_TABLE = "logs"


def _ensure_schema_state_and_log_table(conn) -> None:
    with conn.cursor() as cur:
        cur.execute("CREATE SCHEMA IF NOT EXISTS kaitenhr")
        cur.execute(f"""
            CREATE TABLE IF NOT EXISTS {SCHEMA}.{STATE_TABLE} (
                log_dir VARCHAR(255) NOT NULL,
                log_file VARCHAR(512) NOT NULL,
                last_size BIGINT NOT NULL DEFAULT 0,
                last_line_number INTEGER NOT NULL DEFAULT 0,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (log_dir, log_file)
            )
        """)
        try:
            cur.execute(f"ALTER TABLE {SCHEMA}.{STATE_TABLE} ADD COLUMN IF NOT EXISTS last_line_number INTEGER NOT NULL DEFAULT 0")
        except Exception:
            pass
        cur.execute(f"""
            CREATE TABLE IF NOT EXISTS {SCHEMA}.{LOG_TABLE} (
                id SERIAL PRIMARY KEY,
                log_dir VARCHAR(255) NOT NULL,
                log_file VARCHAR(512) NOT NULL,
                line_number INTEGER NOT NULL,
                content TEXT NOT NULL,
                ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
    conn.commit()


def _get_state(conn, log_dir: str, log_file: str) -> tuple[int, int]:
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT last_size, last_line_number FROM {SCHEMA}.{STATE_TABLE} WHERE log_dir = %s AND log_file = %s",
            (log_dir, log_file),
        )
        row = cur.fetchone()
    if row:
        return int(row[0]), int(row[1])
    return 0, 0


def _set_state(conn, log_dir: str, log_file: str, size: int, line_number: int) -> None:
    with conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO {SCHEMA}.{STATE_TABLE} (log_dir, log_file, last_size, last_line_number, updated_at)
            VALUES (%s, %s, %s, %s, NOW())
            ON CONFLICT (log_dir, log_file) DO UPDATE SET
                last_size = EXCLUDED.last_size,
                last_line_number = EXCLUDED.last_line_number,
                updated_at = NOW()
            """,
            (log_dir, log_file, size, line_number),
        )
    conn.commit()


def _read_new_lines(file_path: Path, last_size: int) -> tuple[list[str], int]:
    """Читает из файла строки начиная с last_size. Возвращает (список строк, новый size)."""
    try:
        size = file_path.stat().st_size
    except OSError:
        return [], last_size
    if size <= last_size:
        return [], size
    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
        f.seek(last_size)
        lines = f.readlines()
    return lines, size


def _process_one_file(
    dir_name: str,
    rel_path: str,
    log_path: Path,
) -> tuple[str, str, int]:
    """
    Обрабатывает один лог-файл: читает новые строки, пачкой вставляет в kaitenhr.logs, обновляет state.
    Возвращает (dir_name, rel_path, num_inserted) для логирования.
    """
    with ConnectionPG_sync(
        host=os.getenv('DB_HOST'),
        port=os.getenv('DB_PORT'),
        database=os.getenv('DB_NAME'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
    ) as conn:
        last_size, last_line = _get_state(conn, dir_name, rel_path)
        lines, new_size = _read_new_lines(log_path, last_size)
        if not lines:
            if new_size != last_size:
                _set_state(conn, dir_name, rel_path, new_size, last_line)
            return (dir_name, rel_path, 0)
        rows = [
            (dir_name, rel_path, last_line + i, line.rstrip("\n"))
            for i, line in enumerate(lines, start=1)
        ]
        with conn.cursor() as cur:
            cur.executemany(
                f"INSERT INTO {SCHEMA}.{LOG_TABLE} (log_dir, log_file, line_number, content) VALUES (%s, %s, %s, %s)",
                rows,
            )
        conn.commit()
        _set_state(conn, dir_name, rel_path, new_size, last_line + len(lines))
        return (dir_name, rel_path, len(lines))


def run_once(logs_base_path: str, max_workers: int = 6) -> None:
    """Один проход: сканирование папок, создание таблиц, инкрементальная дозагрузка (параллельно по файлам)."""
    base = Path(logs_base_path).resolve()
    logger.info("Смотрим папку логов: {}", base)

    if not base.is_dir():
        logger.warning("Директория логов не найдена: {}", base)
        return

    subdirs = [p for p in sorted(base.iterdir()) if p.is_dir()]
    if not subdirs:
        logger.info("Папок с логами не найдено в {} (содержимое: {})", base, list(base.iterdir()) if base.exists() else "—")
        return

    logger.info("Папки логов: {}", [p.name for p in subdirs])

    with ConnectionPG_sync(
        host=os.getenv('DB_HOST'),
        port=os.getenv('DB_PORT'),
        database=os.getenv('DB_NAME'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
    ) as conn:
        _ensure_schema_state_and_log_table(conn)

    tasks = [
        (subdir.name, str(log_path.relative_to(subdir)), log_path)
        for subdir in subdirs
        for log_path in sorted(subdir.rglob("*"))
        if log_path.is_file()
    ]

    if not tasks:
        logger.info("Нет файлов логов для обработки")
        return

    logger.info("Обрабатываем {} файлов (параллельно, до {} потоков)...", len(tasks), max_workers)
    total_inserted = 0
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(_process_one_file, dir_name, rel_path, log_path): (dir_name, rel_path)
            for dir_name, rel_path, log_path in tasks
        }
        for fut in as_completed(futures):
            dir_name, rel_path = futures[fut]
            try:
                _, _, n = fut.result()
                total_inserted += n
                if n > 0:
                    logger.info("Догружено {} строк: {}/{}", n, dir_name, rel_path)
            except Exception as e:
                logger.exception("Ошибка при обработке {}/{}: {}", dir_name, rel_path, e)

    logger.info("Готово. Всего загружено строк в этом цикле: {}", total_inserted)
