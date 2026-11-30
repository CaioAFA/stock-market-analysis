FROM apache/superset:6.1.0

USER root

RUN pip install --no-cache-dir --target /app/.venv/lib/python3.10/site-packages \
    "SQLAlchemy==1.4.54" \
    psycopg2-binary \
    snowflake-sqlalchemy

USER superset
