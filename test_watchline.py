import tempfile, threading, unittest, json
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import app

class MonitorTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app.DB=Path(tmp.name)/"test.db"
        self.server=app.ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
        app.PORT=self.server.server_port
        self.base=f"http://127.0.0.1:{app.PORT}"
        app.init()
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def post(self,path,data):
        req=Request(self.base+path,data=json.dumps(data).encode(),headers={"Content-Type":"application/json","Origin":self.base})
        with urlopen(req,timeout=5) as r: return json.load(r)

    def test_outage(self):
        for path in ["/health","/missing","/missing","/health"]:
            app.check({"id":1,"url":self.base+path})
        with urlopen(self.base+"/api/24") as r: item=json.load(r)[0]
        self.assertEqual(item["history"],[1,0,0,1])
        self.assertEqual(item["uptime"],50)
        self.assertEqual(len(item["incidents"]),1)
        self.assertIsNotNone(item["incidents"][0]["end"])
        self.assertEqual(item["incidents"][0]["reason"],"HTTP 404")
        with urlopen(self.base+"/export") as r: self.assertEqual(len(r.readlines()),5)

    def test_manage(self):
        d={"name":"Example","target":99,"url":self.base+"/"}
        self.post("/add",d)
        with self.assertRaises(HTTPError) as err: self.post("/add",d)
        self.assertEqual(err.exception.code,409)
        self.post("/pause",{"id":2})
        self.assertFalse(app.snapshot(24)[-1]["active"])
        self.post("/remove",{"id":2})
        self.assertEqual(len(app.snapshot(24)),1)

    def test_budget(self):
        rows=[dict(ok=i!=0,ts=i,ms=i,detail="test") for i in range(100)]
        self.assertEqual(app.summary(rows,99)["used"],100)
        self.assertEqual(app.summary(rows,99)["p95"],95)
        self.assertIsNone(app.summary([],99)["uptime"])

    def test_bad_urls(self):
        for url in ["file:///tmp","http://user:pw@localhost","ftp://example.com","http://"]:
            with self.assertRaises(ValueError):app.validate(dict(name="test",url=url,target=99))

    def test_home(self):
        with urlopen(self.base+"/") as r:self.assertIn(b"Service health",r.read())

    def test_origin(self):
        with self.assertRaises(HTTPError) as err:urlopen(self.base+"/check",b"{}")
        self.assertEqual(err.exception.code,403)
