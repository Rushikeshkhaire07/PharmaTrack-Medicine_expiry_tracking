from pathlib import Path

from streamlit import cache_resource
from streamlit.testing.v1 import AppTest

from config import ProductionConfig


def test_registration_opens_dashboard(tmp_path: Path, monkeypatch) -> None:
    database_path = tmp_path / "streamlit-test.db"
    monkeypatch.setattr(
        ProductionConfig,
        "SQLALCHEMY_DATABASE_URI",
        f"sqlite:///{database_path.as_posix()}",
    )
    for name in ("BOOTSTRAP_ADMIN_EMAIL", "BOOTSTRAP_ADMIN_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    cache_resource.clear()

    try:
        entrypoint = Path(__file__).resolve().parents[1] / "streamlit_app.py"
        app = AppTest.from_file(entrypoint, default_timeout=20).run()
        assert not app.exception

        app.segmented_control(key="account_mode").set_value("Create account").run()
        app.text_input[0].set_value("Test User")
        app.text_input[1].set_value("test@example.com")
        app.text_input[3].set_value("secure-test-password")
        app.text_input[4].set_value("secure-test-password")
        app.form_submit_button[0].click().run()

        assert not app.exception
        assert app.session_state["user_id"] > 0
        assert any(title.value == "Dashboard" for title in app.title)
    finally:
        cache_resource.clear()
