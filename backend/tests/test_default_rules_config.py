import pytest

from app.core.config import settings
from app.distribution.default_rules import load_default_rules


def test_load_rules_from_mounted_file(tmp_path, monkeypatch):
    path = tmp_path / "rules.json"
    path.write_text('{"format":"merchant-rules","version":1,"tags":[],"rules":[]}',
                    encoding="utf-8")
    monkeypatch.setattr(settings, "default_rules_path", str(path))
    assert load_default_rules().tags == []


def test_missing_config_does_not_silently_use_builtin_rules(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "default_rules_path", str(tmp_path / "missing.json"))
    with pytest.raises(FileNotFoundError):
        load_default_rules()
