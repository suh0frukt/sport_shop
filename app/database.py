from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

DATABASE_URL = "sqlite:///./sportshop.db"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def apply_schema_patches(engine) -> None:
    """Лёгкие миграции для SQLite (create_all не удаляет столбцы и не меняет NOT NULL)."""
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as conn:
        conn.execute(
            text("CREATE TABLE IF NOT EXISTS _schema_patches (patch TEXT PRIMARY KEY)")
        )

        def applied(name: str) -> bool:
            return (
                conn.execute(text("SELECT 1 FROM _schema_patches WHERE patch = :p"), {"p": name}).fetchone()
                is not None
            )

        def mark(name: str) -> None:
            conn.execute(text("INSERT OR IGNORE INTO _schema_patches (patch) VALUES (:p)"), {"p": name})

        if not applied("drop_product_care"):
            cols = [r[1] for r in conn.execute(text("PRAGMA table_info(products)")).fetchall()]
            if "care" in cols:
                try:
                    conn.execute(text("ALTER TABLE products DROP COLUMN care"))
                except Exception:
                    pass
            mark("drop_product_care")

        if not applied("brands_country_nullable"):
            cols = conn.execute(text("PRAGMA table_info(brands)")).fetchall()
            country = next((c for c in cols if c[1] == "country_id"), None)
            if country is not None and country[3] == 1:
                conn.execute(text("PRAGMA foreign_keys=OFF"))
                try:
                    conn.execute(text("DROP TABLE IF EXISTS brands__patch"))
                    conn.execute(
                        text(
                            "CREATE TABLE brands__patch ("
                            "id INTEGER NOT NULL PRIMARY KEY, "
                            "country_id INTEGER REFERENCES countries(id), "
                            "name VARCHAR(100) NOT NULL UNIQUE)"
                        )
                    )
                    conn.execute(text("INSERT INTO brands__patch SELECT id, country_id, name FROM brands"))
                    conn.execute(text("DROP TABLE brands"))
                    conn.execute(text("ALTER TABLE brands__patch RENAME TO brands"))
                finally:
                    conn.execute(text("PRAGMA foreign_keys=ON"))
            mark("brands_country_nullable")
