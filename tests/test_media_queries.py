import sqlite3

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setenv("MEDIA_ROOT", str(tmp_path / "media"))
    from app import db
    from app.models import Library

    engine = create_engine("sqlite://")
    sessions = sessionmaker(bind=engine)
    monkeypatch.setattr(db, "FTS5_ENABLED", False)
    db.Base.metadata.create_all(engine)
    assert db.ensure_fts5(engine, sessions)
    with sessions() as session:
        session.add_all([Library(id=1, name="A", path="a"), Library(id=2, name="B", path="b")])
        session.commit()
        yield session
    engine.dispose()


def test_full_text_search_paginates_with_a_small_sqlite_parameter_budget(database):
    from app.api.media import _list_media_page
    from app.models import MediaItem

    database.add_all([
        MediaItem(
            id=i,
            library_id=1 if i <= 100 else 2,
            path=f"/{i}.mp4",
            filename=f"SAMPLE-{i:03}.mp4",
            title="Shared catalog",
        )
        for i in range(1, 121)
    ])
    database.commit()
    driver = database.connection().connection.driver_connection
    if hasattr(driver, "setlimit"):
        driver.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 64)

    global_page = _list_media_page(database, q="shared", sort="created_asc", page=2, page_size=10)
    assert global_page.total == 120
    assert [item.id for item in global_page.items] == list(range(11, 21))
    library_page = _list_media_page(database, q="shared", library_id=2, sort="created_asc", page_size=5)
    assert library_page.total == 20
    assert [item.id for item in library_page.items] == list(range(101, 106))

    # A term inside a token falls back to substring search when FTS has no hits.
    substring_page = _list_media_page(database, q="atalog", library_id=2, page_size=5)
    assert substring_page.total == 20
    assert len(substring_page.items) == 5


def test_facet_counts_include_repeated_tag_arrays_and_stay_scoped(database):
    from app.api.media import get_media_facets
    from app.models import MediaItem

    rows = [
        (1, '[" zeta ", "zeta", "beta"]', " Studio A "),
        (1, '[" zeta ", "zeta", "beta"]', "Studio A"),
        (1, '["alpha", "beta"]', "Studio B"),
        (1, 'invalid JSON', ""),
        (2, '["outside"]', "Other studio"),
    ]
    database.add_all([
        MediaItem(
            library_id=library,
            path=f"/{i}.mp4",
            filename=f"{i}.mp4",
            tags_json=tags,
            studio=studio,
        )
        for i, (library, tags, studio) in enumerate(rows)
    ])
    database.commit()

    facets = get_media_facets({}, library_id=1, db=database)
    assert facets.tags == ["zeta", "beta", "alpha"]
    assert facets.studios == ["Studio A", "Studio B"]
