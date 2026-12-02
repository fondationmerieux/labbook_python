# -*- coding:utf-8 -*-
"""v3_6_34_connect_fhir_auth_method

Revision ID: 02db337bc58f
Revises: 1593314a74d3
Create Date: 2026-12-01 09:00:00.000000

"""
from alembic import op
from sqlalchemy import text

from datetime import datetime


# revision identifiers, used by Alembic.
revision = '02db337bc58f'
down_revision = '1593314a74d3'
branch_labels = None
depends_on = None


def upgrade():
    print("--- " + str(datetime.today()) + "---")
    print("START of migration v3_6_34_connect_fhir_auth_method revision=02db337bc58f")

    conn = op.get_bind()

    # Connect always sends its identity in client_secret_basic, so the client created by
    # revision 7c1e5b93a4d2 in client_secret_post was refused a token
    try:
        conn.execute(text(
            "UPDATE oauth2_client SET oacl_token_endpoint_auth_method='client_secret_basic'"
            " WHERE oacl_client_id='labbook-connect-fhir'"))
    except Exception as err:
        print("ERROR update oauth2_client auth method (connect fhir),\n\terr=" + str(err))

    print(str(datetime.today()) + " : END of migration v3_6_34_connect_fhir_auth_method revision=02db337bc58f")


def downgrade():
    """
    No-op by design.

    This migration is intentionally irreversible per the organization's
    forward-only policy. To roll back, restore a verified backup
    taken before revision 02db337bc58f.
    """
    print("downgrade skipped: irreversible migration 02db337bc58f (forward-only policy)")
