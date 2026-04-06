import sys
from pathlib import Path
from sqlalchemy import inspect, text

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.database.models import Base
from app.database.connection import engine


def migrate_digest_columns() -> None:
    inspector = inspect(engine)
    if not inspector.has_table("digests"):
        return

    columns = {col["name"] for col in inspector.get_columns("digests")}
    statements = []

    if "article_type" in columns and "video_type" not in columns:
        statements.append("ALTER TABLE digests RENAME COLUMN article_type TO video_type")

    if "article_id" in columns and "video_id" not in columns:
        statements.append("ALTER TABLE digests RENAME COLUMN article_id TO video_id")

    if not statements:
        return

    with engine.begin() as connection:
        for sql in statements:
            connection.execute(text(sql))


def main() -> None:
    migrate_digest_columns()
    Base.metadata.create_all(engine)
    print("Tables created successfully")

if __name__ == "__main__":
    main()

