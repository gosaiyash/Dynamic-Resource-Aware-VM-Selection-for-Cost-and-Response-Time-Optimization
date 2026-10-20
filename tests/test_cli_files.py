from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_frontend_and_documentation_files_exist():
    assert (ROOT / "frontend" / "index.html").exists()
    assert (ROOT / "frontend" / "app.js").exists()
    assert (ROOT / "frontend" / "styles.css").exists()
    assert (ROOT / "docs" / "MATHEMATICAL_MODEL.md").exists()
    assert (ROOT / "docs" / "ARCHITECTURE.md").exists()


def test_no_http_training_or_tuning_route_is_documented():
    api_source = (ROOT / "src" / "vm_scheduler" / "api.py").read_text(encoding="utf-8")
    assert "@app.post(\"/api/v1/assignments\")" in api_source
    assert "@app.post(\"/api/v1/tune\")" not in api_source
    assert "no HTTP endpoints for training or hyperparameter tuning" in api_source
