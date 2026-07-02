from statorforge.webapp import create_app


def test_index_serves_form():
    app = create_app()
    client = app.test_client()
    r = client.get("/")
    assert r.status_code == 200
    html = r.data.decode()
    for field in ("torque", "rpm", "vdc", "od", "bore", "gap",
                  "magt", "br", "layers", "oz"):
        assert f'name="{field}"' in html
    assert "Design my motor" in html


def test_unknown_download_404():
    app = create_app()
    client = app.test_client()
    assert client.get("/download/nope").status_code == 404
