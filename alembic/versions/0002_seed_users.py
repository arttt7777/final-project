"""Начальные пользователи alice, bob, admin.

В репозитории лежат только bcrypt-хеши, а не пароли. Пароли из задания
(alice-secret, bob-secret, admin-secret) нужны для входа и приёмочных тестов.

Revision ID: 0002_seed_users
Revises: 0001_core_schema
Create Date: 2026-12-18
"""

from alembic import op
import sqlalchemy as sa

revision = "0002_seed_users"
down_revision = "0001_core_schema"
branch_labels = None
depends_on = None

USERS = [
    ("alice", "$2b$12$eJIvmaW.zNiiRWMaKfiFBeV3K4RfCGVpAURKc8NUzYmZ9J0xLquM.", "user"),
    ("bob", "$2b$12$M.UveR1Fi7/TR/YKpa7hbuq2RGzaLYHaHPivshMeLdFxXQtqyAgT.", "user"),
    ("admin", "$2b$12$7T2HTNyygPPwe1EX18g/puB1dlg7XOM9sDP4FDiN29KW8jM2.NXVK", "admin"),
]


def upgrade() -> None:
    statement = sa.text(
        "INSERT INTO users (username, password_hash, role) "
        "VALUES (:username, :password_hash, CAST(:role AS user_role)) "
        "ON CONFLICT (username) DO NOTHING"
    )
    for username, password_hash, role in USERS:
        op.execute(
            statement.bindparams(
                username=username, password_hash=password_hash, role=role
            )
        )


def downgrade() -> None:
    op.execute(
        sa.text("DELETE FROM users WHERE username IN ('alice', 'bob', 'admin')")
    )
