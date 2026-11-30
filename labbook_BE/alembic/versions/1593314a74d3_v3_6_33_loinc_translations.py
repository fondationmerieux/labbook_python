# -*- coding:utf-8 -*-
"""v3_6_33_loinc_translations

Revision ID: 1593314a74d3
Revises: b2ef0260cddd
Create Date: 2026-11-17 09:00:00.000000

"""
from alembic import op
from sqlalchemy import text

from datetime import datetime


# revision identifiers, used by Alembic.
revision = '1593314a74d3'
down_revision = 'b2ef0260cddd'
branch_labels = None
depends_on = None


def upgrade():
    print("--- " + str(datetime.today()) + "---")
    print("START of migration v3_6_33_loinc_translations revision=1593314a74d3")

    conn = op.get_bind()

    # ask for update translation in DB
    try:
        # insert a line in init_version
        conn.execute(text("insert into init_version (ini_date, ini_stat) values (NOW(), 'Y')"))
    except Exception as err:
        print("ERROR insert init_version,\n\terr=" + str(err))

    print(str(datetime.today()) + " : END of migration v3_6_33_loinc_translations revision=1593314a74d3")


def downgrade():
    """
    No-op by design.

    This migration is intentionally irreversible per the organization's
    forward-only policy. To roll back, restore a verified backup
    taken before revision 1593314a74d3.
    """
    print("downgrade skipped: irreversible migration 1593314a74d3 (forward-only policy)")
