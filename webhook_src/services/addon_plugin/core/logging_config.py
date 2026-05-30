"""
Production-ready logging configuration using standard Python logging
Works reliably with uvicorn, Docker, and process managers
"""

import logging
import logging.handlers
import os
import sys
from pathlib import Path


def setup_logging():
    """
    Configure standard Python logging for production use
    
    Environment variables:
    - LOG_LEVEL: Set logging level (DEBUG, INFO, WARNING, ERROR). Default: INFO
    - LOG_TO_FILE: Set to "true" to also log to file. Default: true
    - LOG_FILE: Log file path. Default: logs/kaiten_hr_addon.log
    - LOG_MAX_SIZE: Max log file size in MB. Default: 50
    - LOG_BACKUP_COUNT: Number of backup files to keep. Default: 5
    """
    
    # Get configuration from environment
    log_level = os.getenv("LOG_LEVEL", "INFO").upper()
    log_to_file = os.getenv("LOG_TO_FILE", "true").lower() == "true"
    log_file = os.getenv("LOG_FILE", "logs/kaiten_hr_addon.log")
    max_size_mb = int(os.getenv("LOG_MAX_SIZE", "50"))
    backup_count = int(os.getenv("LOG_BACKUP_COUNT", "5"))
    
    # Validate log level
    numeric_level = getattr(logging, log_level, logging.INFO)
    
    # Create logs directory if needed and resolve log file path
    resolved_log_file = log_file
    if log_to_file:
        log_path = Path(log_file)
        # Если путь относительный, делаем его абсолютным относительно /app/logs
        if not log_path.is_absolute():
            # Определяем базовую директорию логов
            # В Docker контейнере это /app/logs, в локальной разработке - logs
            base_logs_dir = Path("/app/logs") if Path("/app/logs").exists() else Path("logs")
            log_path = base_logs_dir / log_path.name
        log_path.parent.mkdir(parents=True, exist_ok=True)
        resolved_log_file = str(log_path)
    
    # Configure root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)
    
    # Clear existing handlers
    root_logger.handlers.clear()
    
    # Create formatter
    formatter = logging.Formatter(
        fmt='%(asctime)s | %(levelname)-8s | %(name)s:%(funcName)s:%(lineno)d - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(numeric_level)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)
    
    # File handler with rotation
    if log_to_file:
        file_handler = logging.handlers.RotatingFileHandler(
            resolved_log_file,
            maxBytes=max_size_mb * 1024 * 1024,  # Convert MB to bytes
            backupCount=backup_count,
            encoding='utf-8'
        )
        file_handler.setLevel(numeric_level)
        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)
    
    # Reduce noise from external libraries
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.pool").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    
    # Log configuration
    logger = logging.getLogger(__name__)
    logger.info(f"Logging configured - Level: {log_level}")
    if log_to_file:
        logger.info(f"File logging enabled: {resolved_log_file} (max {max_size_mb}MB, {backup_count} backups)")
    
    return logging.getLogger()
    

def get_logger(name: str = None):
    """
    Get a standard Python logger instance
    
    Args:
        name: Logger name (optional, uses caller module if not provided)
    
    Returns:
        Standard logging.Logger instance
    """
    if name:
        return logging.getLogger(name)
    return logging.getLogger()


# Преднастроенный logger для быстрого использования
log = logging.getLogger(__name__)