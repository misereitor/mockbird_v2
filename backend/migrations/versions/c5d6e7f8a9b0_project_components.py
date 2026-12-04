"""project_components

Revision ID: c5d6e7f8a9b0
Revises: a7b8c9d0e1f2
Create Date: 2026-12-03 12:00:00.000000

Component store por projeto: biblioteca de componentes (presets e criados
pelo usuário) com HTML de origem. DDL via op.execute porque o app nunca
chama Base.metadata.create_all.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "c5d6e7f8a9b0"
down_revision: Union[str, None] = "a7b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "project_components" (
            "id" VARCHAR(36) NOT NULL,
            "project_id" VARCHAR(36) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            "component_id" VARCHAR(120) NOT NULL,
            "name" VARCHAR(255) NOT NULL,
            "source_html" TEXT NOT NULL,
            "category" VARCHAR(80),
            "is_preset" BOOLEAN NOT NULL,
            "created_at" TIMESTAMP NOT NULL,
            "updated_at" TIMESTAMP NOT NULL,
            CONSTRAINT "project_components_pkey" PRIMARY KEY ("id"),
            CONSTRAINT "uq_project_component" UNIQUE ("project_id", "component_id")
        )
        """
    )
    op.execute('CREATE INDEX IF NOT EXISTS "ix_project_components_project_id" ON "project_components" ("project_id")')


def downgrade() -> None:
    op.execute('DROP INDEX IF EXISTS "ix_project_components_project_id"')
    op.execute('DROP TABLE IF EXISTS "project_components"')
