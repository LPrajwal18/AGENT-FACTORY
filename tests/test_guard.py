from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from agent_factory.api.guard import LOOPBACK, Guard, default_gateway, lan_token

ROUTE = ("Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\n"
         "eth0\t00000000\t01B01EAC\t0003\t0\t0\t0\t00000000\n"
         "eth0\t00B01EAC\t00000000\t0001\t0\t0\t0\t00F0FFFF\n")


def app(token=None):
    a = FastAPI()

    @a.get("/api/x")
    @a.post("/api/x")
    async def x(req: Request):
        return {"trusted": req.scope["af_trusted"]}

    a.add_middleware(Guard, trusted=LOOPBACK | {"172.30.176.1"}, token=token)
    return a


def client(a, host):
    async def as_host(scope, receive, send):
        scope["client"] = (host, 5000)
        await a(scope, receive, send)
    return TestClient(as_host, base_url="http://127.0.0.1")


def test_gateway_from_route_table(tmp_path):
    (tmp_path / "route").write_text(ROUTE)
    assert default_gateway(tmp_path / "route") == "172.30.176.1"
    assert default_gateway(tmp_path / "missing") is None


def test_only_loopback_and_gateway_may_change_state(tmp_path):
    lan, gw, lo = (client(app(), h) for h in ("192.168.1.9", "172.30.176.1", "127.0.0.1"))
    assert lan.post("/api/x").status_code == 403 and lan.get("/api/x").json() == {"trusted": False}
    assert gw.post("/api/x").json() == {"trusted": True} and lo.post("/api/x").json() == {"trusted": True}

    token = lan_token(tmp_path)
    assert lan_token(tmp_path) == token and (tmp_path / "lan-token").stat().st_mode & 0o777 == 0o600
    lan = client(app(token), "192.168.1.9")
    assert lan.post("/api/x").status_code == 403 and lan.post("/api/x", headers={"X-AF-Token": "nope"}).status_code == 403
    assert lan.post("/api/x", headers={"X-AF-Token": token}).json() == {"trusted": True}
    assert lan.post(f"/api/x?token={token}").status_code == 200

    async def as_loopback(scope, receive, send):
        scope["client"] = ("127.0.0.1", 5000)
        await app()(scope, receive, send)

    tunneled = TestClient(as_loopback, base_url="https://agent-factory.nport.online")
    assert tunneled.post("/api/x").status_code == 403
    assert tunneled.get("/api/x").json() == {"trusted": False}


def test_public_demo_allows_briefs_but_not_settings(monkeypatch):
    monkeypatch.setenv("AGENT_FACTORY_PUBLIC_DEMO", "1")
    a = FastAPI()

    @a.post("/api/briefs")
    @a.post("/api/briefs/{sid}/cancel")
    @a.post("/api/blueprint/approve")
    @a.post("/api/blueprint/edit")
    @a.post("/api/approvals/{aid}")
    @a.post("/api/settings")
    @a.post("/api/connectors/github")
    @a.post("/api/gemini/client")
    @a.post("/api/data/upload")
    @a.post("/api/budget/settings")
    @a.post("/api/fleet/deploy")
    async def write(req: Request):
        return {"trusted": req.scope["af_trusted"]}

    a.add_middleware(Guard, trusted=LOOPBACK)

    async def as_loopback(scope, receive, send):
        scope["client"] = ("127.0.0.1", 5000)
        await a(scope, receive, send)

    tunneled = TestClient(as_loopback, base_url="https://bali-blah-pat-streams.trycloudflare.com")
    for path in ("/api/briefs", "/api/briefs/abc/cancel", "/api/blueprint/approve", "/api/blueprint/edit", "/api/approvals/gate1"):
        brief = tunneled.post(path)
        assert brief.status_code == 200 and brief.json() == {"trusted": False}
    for path in ("/api/settings", "/api/connectors/github", "/api/gemini/client", "/api/data/upload",
                 "/api/budget/settings", "/api/fleet/deploy"):
        assert tunneled.post(path).status_code == 403

    monkeypatch.delenv("AGENT_FACTORY_PUBLIC_DEMO")
    assert tunneled.post("/api/briefs").status_code == 403

    monkeypatch.setenv("AGENT_FACTORY_PUBLIC_DEMO", "1")

    async def as_lan(scope, receive, send):
        scope["client"] = ("192.168.1.9", 5000)
        await a(scope, receive, send)

    assert TestClient(as_lan, base_url="http://127.0.0.1").post("/api/briefs").status_code == 403
