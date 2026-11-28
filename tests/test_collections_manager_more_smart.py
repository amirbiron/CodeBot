from types import SimpleNamespace
import pytest

from database.collections_manager import CollectionsManager


class AggSpy:
    def __init__(self, rows):
        self.rows = rows
        self.last_pipeline = None
    def aggregate(self, pipeline, allowDiskUse=True):
        self.last_pipeline = pipeline
        return list(self.rows)


class DB:
    def __init__(self):
        self.user_collections = SimpleNamespace(create_indexes=lambda *a, **k: None, insert_one=lambda doc: SimpleNamespace(inserted_id='id1'))
        self.collection_items = SimpleNamespace(create_indexes=lambda *a, **k: None)
        self.code_snippets = AggSpy([{ 'file_name': 'a.py' }])


@pytest.fixture()
def mgr() -> CollectionsManager:
    return CollectionsManager(DB())


def _get_match_from_pipeline(mgr: CollectionsManager):
    pl = mgr.code_snippets.last_pipeline  # type: ignore[attr-defined]
    assert isinstance(pl, list) and pl and '$match' in pl[0]
    return pl[0]['$match']


def test_compute_tags_only(mgr: CollectionsManager):
    rules = { 'tags': ['t1', 't2'] }
    _ = mgr.compute_smart_items(1, rules, limit=5)
    mt = _get_match_from_pipeline(mgr)
    assert isinstance(mt.get('tags'), dict) and '$all' in mt['tags']
    assert set(mt['tags']['$all']) == {'t1', 't2'}


def test_compute_repo_tag_only(mgr: CollectionsManager):
    rules = { 'repo_tag': 'repo:core' }
    _ = mgr.compute_smart_items(2, rules, limit=5)
    mt = _get_match_from_pipeline(mgr)
    assert mt.get('tags') == 'repo:core'


def test_compute_tags_and_repo_tag_appends(mgr: CollectionsManager):
    rules = { 'tags': ['t1'], 'repo_tag': 'repo:core' }
    _ = mgr.compute_smart_items(3, rules, limit=5)
    mt = _get_match_from_pipeline(mgr)
    assert isinstance(mt.get('tags'), dict) and '$all' in mt['tags']
    assert set(mt['tags']['$all']) == {'t1', 'repo:core'}


def _stage_names(pipeline):
    return [next(iter(stage)) for stage in pipeline]


def test_a_query_rule_is_projected_before_the_sort_that_picks_the_latest(mgr: CollectionsManager):
    """כלל עם ``query`` מוסיף ``$text``, ובעותק הצינור שהיה כאן המיון שלפני הקיבוץ החזיק את כל הגרסאות
    המתאימות עם הקוד (שגיאה 292 מעל תקרת המיון). עכשיו זה הצינור של ``_latest_per_file_page``."""
    _ = mgr.compute_smart_items(4, {"query": "retry"}, limit=5)
    pl = mgr.code_snippets.last_pipeline  # type: ignore[attr-defined]
    assert _stage_names(pl)[:3] == ["$match", "$project", "$sort"], pl
    assert "code" not in pl[1]["$project"]


def test_without_rules_the_pipeline_keeps_the_distinct_scan_shape(mgr: CollectionsManager):
    _ = mgr.compute_smart_items(4, {}, limit=5)
    pl = mgr.code_snippets.last_pipeline  # type: ignore[attr-defined]
    assert _stage_names(pl)[:5] == ["$match", "$sort", "$group", "$replaceRoot", "$project"], pl
