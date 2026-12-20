import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

from config import settings

logger = logging.getLogger(__name__)


class RedactingFormatter(logging.Formatter):
    def format(self, record):
        text = super().format(record)
        for secret in (settings.telegram_bot_token, settings.api_token):
            if secret:
                text = text.replace(secret, "[скрыто]")
        return re.sub(r"(?i)(/bot)\d+:[\w-]+", r"\1[скрыто]", text)


def setup_logging() -> None:
    """Настраивает логирование в консоль и ротационный файл."""
    log_dir = Path("logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file_path = log_dir / "bot.log"

    formatter = RedactingFormatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        log_file_path,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)
    logger.info("Логирование инициализировано. Файл логов: %s", log_file_path.resolve())

