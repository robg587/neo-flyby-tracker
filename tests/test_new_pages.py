from ui import size_picture
from ui.size_picture import size_svg
from tests.test_app import run


def test_size_picture_is_to_scale_and_skips_flat_things():
    svg = size_svg(330, lambda m: f"{m:,.0f} m")
    assert 'alt="The asteroid, about 330 m wide, drawn to scale next to the Eiffel Tower, 330 m tall."' in svg
    assert "football" not in size_svg(110, lambda m: f"{m} m")
    assert size_svg(float("nan"), str) == "" and size_svg(None, str) == ""
    assert size_picture._thing_for(2000) == "the Empire State Building"


def test_safe_page_reads_live_lists(monkeypatch, tmp_path):
    import pandas as pd
    import ui.safe_view as sv
    sentry = pd.DataFrame([dict(des="29075", impact_prob=3.3e-4, palermo_cum=-0.99, torino_max=float("nan"),
                                impact_years="2880-2880", diameter_m=1300.0),
                           dict(des="2010 RF12", impact_prob=0.1, palermo_cum=-2.9, torino_max=0.0,
                                impact_years="2095-2122", diameter_m=7.0)])
    monkeypatch.setattr(sv, "load_sentry", lambda: sentry)
    monkeypatch.setattr(sv, "load_counts", lambda: {"all": 43497, "km": 868, "big": 11699})
    at = run(monkeypatch, tmp_path, params={"v": "safe"})
    assert not at.exception
    shown = " ".join(m.value for m in at.markdown)
    assert "43,497 near Earth asteroids" in shown and "about 47% of the roughly 25,000" in shown
    assert "Asteroid 29075** is about 1,300 m wide, with odds of about 1 in 3,000 of hitting Earth in 2880" in shown
    assert any(b.label == "Open 29075's page" for b in at.button)


def test_fresh_code_drops_changed_project_modules(tmp_path, monkeypatch):
    import sys
    import fresh_code
    (tmp_path / "ui").mkdir()
    mod = tmp_path / "ui" / "thing.py"
    mod.write_text("X = 1\n")
    monkeypatch.setattr(fresh_code, "ROOT", tmp_path)
    monkeypatch.setattr(fresh_code, "_last", {"stamp": None})
    monkeypatch.syspath_prepend(str(tmp_path))
    sys.modules.pop("ui.thing", None)
    import importlib
    monkeypatch.setitem(sys.modules, "fake_thing", type(sys)("fake_thing"))
    sys.modules["fake_thing"].__file__ = str(mod)
    assert fresh_code.check() is True                  # the first run clears anything already loaded
    sys.modules["fake_thing"] = type(sys)("fake_thing")
    sys.modules["fake_thing"].__file__ = str(mod)
    assert fresh_code.check() is False                 # nothing changed
    import os
    os.utime(mod, ns=(1, 1))                           # a deploy changes the file
    assert fresh_code.check() is True
    assert "fake_thing" not in sys.modules and "fresh_code" in sys.modules and "__main__" in sys.modules
    importlib.invalidate_caches()


def test_code_version_reads_the_checkout(tmp_path):
    from ui.core import code_version
    git = tmp_path / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "refs" / "heads" / "main").write_text("cb0e8a3abcdef\n")
    assert code_version(tmp_path) == "cb0e8a3"
    (git / "refs" / "heads" / "main").unlink()
    (git / "packed-refs").write_text("# pack-refs\n1234567deadbeef refs/heads/main\n")
    assert code_version(tmp_path) == "1234567"
    (git / "HEAD").write_text("abcdef0123\n")
    assert code_version(tmp_path) == "abcdef0"
    assert code_version(tmp_path / "nowhere") == ""
