"""settings.py: where the default feed export writes."""
import importlib
import os

import pytest


def load_settings(monkeypatch, feeds_dir=None):
    if feeds_dir is None:
        monkeypatch.delenv("PP_FEEDS_DIR", raising=False)
    else:
        monkeypatch.setenv("PP_FEEDS_DIR", feeds_dir)
    import PoliticalPoller.settings as settings
    return importlib.reload(settings)


def test_feed_files_default_to_data_feeds_at_the_repo_root(monkeypatch):
    settings = load_settings(monkeypatch)
    (uri,) = settings.FEEDS
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    assert os.path.dirname(uri) == os.path.join(root, "data", "feeds")
    assert os.path.basename(uri) == "%(name)s_%(site)s_%(time)s.jsonl"


def test_feed_location_does_not_depend_on_the_working_directory(monkeypatch, tmp_path):
    before = list(load_settings(monkeypatch).FEEDS)
    monkeypatch.chdir(tmp_path)
    assert list(load_settings(monkeypatch).FEEDS) == before
    assert os.path.isabs(before[0])


def test_pp_feeds_dir_overrides_the_directory(monkeypatch, tmp_path):
    settings = load_settings(monkeypatch, str(tmp_path / "archive"))
    (uri,) = settings.FEEDS
    assert os.path.dirname(uri) == str(tmp_path / "archive")


def test_the_pipelines_are_still_registered(monkeypatch):
    settings = load_settings(monkeypatch)
    assert any("ElectionCandidateValidationPipeline" in p for p in settings.ITEM_PIPELINES)
