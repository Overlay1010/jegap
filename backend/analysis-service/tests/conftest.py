"""빈 시험용 DB: 만들어 쓰고 지운다 (서빙 DB의 데이터는 건드리지 않는다)."""

import os

import psycopg
import pytest
from jegap_pipeline import db
from psycopg.conninfo import make_conninfo

NAME = "pytest_empty"


@pytest.fixture
def empty_db():
    try:
        admin = psycopg.connect(db.conninfo(), autocommit=True, connect_timeout=2)
    except psycopg.OperationalError:
        if os.environ.get("CI"):
            raise
        pytest.skip("서빙 DB 없음")
    with admin:
        admin.execute(f"DROP DATABASE IF EXISTS {NAME}")
        admin.execute(f"CREATE DATABASE {NAME}")
        with psycopg.connect(make_conninfo(db.conninfo(), dbname=NAME)) as c:
            yield c
        admin.execute(f"DROP DATABASE {NAME}")
