import os

def test_environment_dry_run():
    """Verify that REACH_DRY_RUN is enabled during testing."""
    assert os.getenv("REACH_DRY_RUN") == "1"

def test_app_imports():
    """Verify that core app modules can be imported."""
    import reach.app
    assert reach.app.app is not None
