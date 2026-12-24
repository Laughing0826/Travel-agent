import struct

from app import main


def test_it_can_be_put_on_a_home_screen(web):
    page = web.get("/").text
    r = web.get("/static/manifest.webmanifest")
    app = r.json()
    assert '<link rel="manifest" href="/static/manifest.webmanifest">' in page
    assert r.headers["content-type"].startswith("application/manifest+json")
    assert (app["display"], app["start_url"], app["scope"]) == ("standalone", "/", "/")
    for icon in app["icons"]:
        png = (main.STATIC / icon["src"].removeprefix("/static/")).read_bytes()
        assert "{}x{}".format(*struct.unpack(">II", png[16:24])) == icon["sizes"]
