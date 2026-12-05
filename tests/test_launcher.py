import pytest

from app.build import source_identity
from app.main import create_app
from scripts.run_local import choose_port, matches


def test_stale_server_is_not_reused():
    expected = source_identity()
    old = {'mode': 'local-development', 'version': '0.1.0'}
    port, reuse, stale = choose_port(expected, probe=lambda p: old if p == 8000 else None,
                                    available=lambda p: p != 8000)
    assert port == 8001 and not reuse and stale == [8000]


def test_matching_build_reused_on_alternate_port():
    expected = source_identity()
    result = {'mode': 'local-development', **expected}
    port, reuse, _ = choose_port(expected, probe=lambda p: result if p == 8003 else None,
                                available=lambda p: p != 8003)
    assert (port, reuse) == (8003, True)


def test_foreign_workspace_or_stale_source_does_not_match():
    expected = source_identity()
    for change in [{'workspace_id': 'elsewhere'}, {'build_id': 'old-source'}]:
        assert not matches({'mode': 'local-development', **expected, **change}, expected)
    assert not matches(None, expected)
    assert not matches([], expected)


def test_all_ports_occupied():
    with pytest.raises(RuntimeError):
        choose_port(source_identity(), probe=lambda p: None, available=lambda p: False)


def test_health_captures_identity_at_startup(tmp_path):
    app = create_app(tmp_path)
    health = next(r.endpoint for r in app.routes if getattr(r, 'path', None) == '/api/v1/health')()
    assert health['version'] == source_identity()['version']
    assert '.xls' in health['supported_formats']
    assert health['build_id'] == source_identity()['build_id']
