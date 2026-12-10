"""Business Central on more than one server (10 Dec 2026: company RHG on BCRHG)."""
import bc_client
import config


class FakeResp:
    def __init__(self, rows):
        self.status_code, self._rows, self.text = 200, rows, ""

    def json(self):
        return {"value": self._rows}


class FakeSession:
    def __init__(self, name, log):
        self.name, self.log = name, log

    def get(self, url, params=None, timeout=None, headers=None):
        self.log.append((self.name, url))
        if url.endswith("/Company"):
            return FakeResp([{"Name": "SALT"}, {"Name": "TBM"}] if self.name == "main" else [{"Name": "RHG"}, {"Name": "SALT"}])
        return FakeResp([{"No": 1}])


def test_company_on_another_server(monkeypatch):
    log = []
    monkeypatch.setattr(config, "BC_SERVERS", [{"name": "RHG", "url": "http://bcrhg:7080/RHG/ODataV4", "username": "u", "password": "p",
                                                "auth": "basic", "entities": {"pbfinance": "powerbifinance"}, "companies": [], "verify": True}])
    monkeypatch.setattr(bc_client, "_session", lambda *a, **k: FakeSession("rhg" if a else "main", log))
    c = bc_client.BCClient()
    assert c.companies() == ["SALT", "TBM", "RHG"]          # SALT stays on the main server
    assert c._url("RHG", "pbfinance") == "http://bcrhg:7080/RHG/ODataV4/Company('RHG')/powerbifinance"
    assert c._url("SALT", "pbfinance").startswith(config.BC_BASE_URL)
    c._get_all(c._url("RHG", "G_LEntries"))
    c._get_all(c._url("SALT", "G_LEntries"))
    assert log[-2] == ("rhg", "http://bcrhg:7080/RHG/ODataV4/Company('RHG')/G_LEntries")
    assert log[-1][0] == "main"


def test_server_down_keeps_the_main_companies(monkeypatch):
    monkeypatch.setattr(config, "BC_SERVERS", [{"name": "RHG", "url": "http://bcrhg:7080/RHG/ODataV4", "username": "", "password": "",
                                                "auth": "basic", "entities": {}, "companies": ["RHG"], "verify": True}])

    class Down(FakeSession):
        def get(self, url, **k):
            if "bcrhg" in url:
                import requests
                raise requests.RequestException("refused")
            return super().get(url, **k)
    log = []
    monkeypatch.setattr(bc_client, "_session", lambda *a, **k: Down("rhg" if a else "main", log))
    c = bc_client.BCClient()
    assert c.companies() == ["SALT", "TBM"]
    assert "RHG" in c.server_errors


def test_a_company_in_capitals_is_read_as_bc_spells_it(monkeypatch):
    # Unicorn asked for "ZOI GREECE" and "RKS REVO HOSPITALITY GROUP": BC's address is case-sensitive (HTTP 404)
    monkeypatch.setattr(config, "BC_SERVERS", [])

    class Main(FakeSession):
        def get(self, url, params=None, timeout=None, headers=None):
            if url.endswith("/Company"):
                self.log.append((self.name, url))
                return FakeResp([{"Name": "SALT"}, {"Name": "Zoi Greece"}, {"Name": "RKS Revo Hospitality Group"}])
            return super().get(url, params, timeout, headers)
    log = []
    monkeypatch.setattr(bc_client, "_session", lambda *a, **k: Main("main", log))
    c = bc_client.BCClient()
    assert c._url("ZOI GREECE", "G_LEntries").endswith("/Company('Zoi%20Greece')/G_LEntries")
    assert "Company('RKS%20Revo%20Hospitality%20Group')" in c._url("RKS REVO HOSPITALITY GROUP", "G_LEntries")
    assert c._url("SALT", "G_LEntries").endswith("/Company('SALT')/G_LEntries")
    assert c._url("NOPE", "x").endswith("/Company('NOPE')/x")              # unknown: as given, BC answers
