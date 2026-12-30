import os
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.orm import declarative_base

# Используем PostgreSQL на Render, SQLite локально.
# В production отсутствие DATABASE_URL — ошибка конфигурации, а не повод
# молча создать локальный SQLite-файл.
_IS_PRODUCTION = bool(os.environ.get("RENDER")) or os.environ.get("ENVIRONMENT", "").lower() == "production"
if _IS_PRODUCTION and not os.environ.get("DATABASE_URL"):
    raise RuntimeError("DATABASE_URL must be set in production")
DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./birge.db")

# Render отдаёт postgres:// или postgresql://.
# В SQLAlchemy 2.1+ дефолтный драйвер postgresql:// изменился на psycopg v3.
# Явно задаём драйвер +psycopg2 для установленного пакета psycopg2-binary:
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg2://", 1)
elif DATABASE_URL.startswith("postgresql://") and not DATABASE_URL.startswith("postgresql+"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://", 1)

# connect_args нужен только для SQLite; в PostgreSQL ставим сетевые и query таймауты.
is_sqlite = DATABASE_URL.startswith("sqlite")
connect_args = (
    {"check_same_thread": False}
    if is_sqlite
    else {
        "connect_timeout": 5,
        "options": "-c statement_timeout=15000 -c lock_timeout=5000 -c idle_in_transaction_session_timeout=10000",
    }
)

engine_kwargs = {
    "connect_args": connect_args,
    "pool_pre_ping": True,
}

if not is_sqlite:
    # Оптимизация пула соединений для PostgreSQL (безопасно для лимитов Render)
    engine_kwargs.update({
        "pool_size": 5,
        "max_overflow": 10,
        "pool_recycle": 300,
        "pool_timeout": 30,
    })

engine = create_engine(DATABASE_URL, **engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
