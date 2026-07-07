import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass
class Settings:
    db_path: Path
    api_token: str


def load_settings() -> Settings:
    load_dotenv()
    return Settings(
        db_path=Path(os.environ.get("TODO_DB_PATH", "./todo.db")),
        api_token=os.environ.get("TODO_API_TOKEN", "changeme"),
    )
