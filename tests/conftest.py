import pytest

from jobfinder.schemas.contracts import Evidence, Preferences, ProfileContent
from jobfinder.services.storage import Storage
from jobfinder.storage.database import Database


@pytest.fixture
def system(tmp_path):
    db = Database(tmp_path / "synthetic.sqlite3").initialize()
    storage = Storage(db)
    source = storage.register_source("synthetic", "Synthetic listings, not a real portal")
    profiles = []
    for title in ("Synthetic Computing CV", "Synthetic Mathematics CV"):
        scoped = storage.profile(storage.create_profile(title))
        evidence = scoped.add_evidence(
            Evidence(kind="project", title="Synthetic project", description="Synthetic evidence")
        )
        pv, pref = scoped.revise(
            ProfileContent(professional_summary=title),
            Preferences(),
            [evidence],
            expected_revision=0,
        )
        search = scoped.create_search("Synthetic search", [source])
        run = scoped.start_run(search, "first-run")
        profiles.append(
            {
                "store": scoped,
                "evidence": evidence,
                "version": pv,
                "preferences": pref,
                "search": search,
                "run": run,
            }
        )
    yield db, storage, source, profiles
    db.close()
