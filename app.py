"""Watchline - local HTTP availability monitor. Python 3.10+."""
import csv, io, json, math, socket, sqlite3, threading, time, webbrowser
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parent
DB = ROOT / "watchline.db"
PORT = 3187
wake = threading.Event()
clock = time.time

@contextmanager
def database():
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()

def init():
    with database() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS monitors(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, url TEXT UNIQUE, target REAL, active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS samples(mid INTEGER, ts INTEGER, ok INTEGER, ms INTEGER, detail TEXT);
        CREATE INDEX IF NOT EXISTS series ON samples(mid,ts);
        """)
        if not db.execute("SELECT 1 FROM sqlite_sequence WHERE name='monitors'").fetchone():
            db.execute("INSERT INTO monitors(name,url,target) VALUES(?,?,?)",("Watchline local",f"http://127.0.0.1:{PORT}/health",99.9))

def validate(data):
    name, url = data["name"].strip(), data["url"].strip()
    target = float(data["target"])
    parts = urlsplit(url)
    if not name or len(name)>60 or len(url)>1024 or not 90<=target<=99.99:
        raise ValueError
    if parts.scheme not in ("http","https") or not parts.hostname or parts.username is not None or parts.port==0 or any(c.isspace() for c in url):
        raise ValueError
    url.encode("ascii")
    return name,url,target

def check(item):
    start = time.monotonic()
    try:
        with urlopen(Request(item["url"],headers={"User-Agent":"Watchline/1.0"}),timeout=6) as r:
            ok, detail = 200<=r.status<400, f"HTTP {r.status}"
    except HTTPError as e:
        ok, detail = False, f"HTTP {e.code}"
        e.close()
    except Exception as e:
        ok, detail = False, str(getattr(e,"reason",e))[:110]
    elapsed = round((time.monotonic()-start)*1000)
    with database() as db:
        db.execute("INSERT INTO samples SELECT id,?,?,?,? FROM monitors WHERE id=? AND active=1",
                   (int(clock()),int(ok),elapsed,detail,item["id"]))

def worker():
    with ThreadPoolExecutor(max_workers=6) as pool:
        while True:
            wake.clear()
            with database() as db:
                db.execute("DELETE FROM samples WHERE ts<?",(int(clock())-30*86400,))
                items = db.execute("SELECT * FROM monitors WHERE active=1").fetchall()
            list(pool.map(check,items))
            wake.wait(60)

def summary(rows,target):
    n=len(rows)
    failed=sum(1 for r in rows if not r["ok"])
    used=round(10000*failed/n/(100-target),5) if n else None
    times=sorted(r["ms"] for r in rows if r["ok"])
    incidents=[]
    for r in rows:
        pending=incidents and incidents[-1]["end"] is None
        if not r["ok"] and not pending:
            incidents.append(dict(start=r["ts"],end=None,reason=r["detail"]))
        elif r["ok"] and pending:
            incidents[-1]["end"]=r["ts"]
    return dict(count=n,uptime=100*(n-failed)/n if n else None,used=used,
                p95=times[math.ceil(.95*len(times))-1] if times else None,
                history=[r["ok"] for r in rows[-48:]],last=dict(rows[-1]) if n else None,
                incidents=incidents[-10:][::-1])

def snapshot(hours):
    result=[]
    with database() as db:
        for m in db.execute("SELECT * FROM monitors"):
            rows=db.execute("SELECT ts,ok,ms,detail FROM samples WHERE mid=? AND ts>=? ORDER BY ts,rowid",
                            (m["id"],int(clock())-hours*3600)).fetchall()
            result.append({**dict(m),**summary(rows,m["target"])})
    return sorted(result,key=lambda m:(not m["active"],-(m["used"] if m["used"] is not None else -1)))

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def reply(self,data,code=200,mime="application/json"):
        body=data if isinstance(data,bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type",mime)
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Length",str(len(body)))
        if mime=="text/csv":
            self.send_header("Content-Disposition","attachment; filename=watchline.csv")
        self.end_headers()
        self.wfile.write(body)
    def valid(self):
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}",f"localhost:{PORT}")
    def do_GET(self):
        if not self.valid(): return self.reply({},403)
        if self.path=="/": return self.reply((ROOT/"index.html").read_bytes(),200,"text/html; charset=utf-8")
        if self.path=="/health": return self.reply({"status":"up"})
        if self.path in ("/api/24","/api/720"): return self.reply(snapshot(int(self.path.split("/")[-1])))
        if self.path=="/export":
            buf=io.StringIO()
            w=csv.writer(buf)
            w.writerow(["monitor","unix_time","success","response_ms"])
            with database() as db:
                for name,*tail in db.execute("SELECT name,ts,ok,ms FROM samples JOIN monitors ON mid=id ORDER BY ts DESC"):
                    w.writerow([("'" if name.startswith(("=","+","-","@")) else "")+name,*tail])
            return self.reply(buf.getvalue().encode(),200,"text/csv")
        self.reply({},404)
    def do_POST(self):
        if not self.valid() or self.headers.get("Origin")!="http://"+self.headers["Host"] or self.headers.get("Content-Type")!="application/json":
            return self.reply({},403)
        try:
            size=int(self.headers["Content-Length"])
            if not 0<size<=4096: raise ValueError
            data=json.loads(self.rfile.read(size))
            with database() as db:
                if self.path=="/add":
                    db.execute("INSERT INTO monitors(name,url,target) VALUES(?,?,?)",validate(data))
                elif self.path=="/pause":
                    db.execute("UPDATE monitors SET active=1-active WHERE id=?",(int(data["id"]),))
                elif self.path=="/remove":
                    mid=int(data["id"])
                    db.execute("DELETE FROM monitors WHERE id=?",(mid,))
                    db.execute("DELETE FROM samples WHERE mid=?",(mid,))
                elif self.path!="/check": return self.reply({},404)
        except sqlite3.IntegrityError: return self.reply({"error":"This URL is already monitored."},409)
        except (TypeError,ValueError,KeyError,AttributeError): return self.reply({"error":"Check the name, URL and target."},400)
        wake.set()
        self.reply({"ok":True})

if __name__=="__main__":
    import sys
    server=ThreadingHTTPServer(("127.0.0.1",PORT),Handler)
    init()
    threading.Thread(target=worker,daemon=True).start()
    address=f"http://127.0.0.1:{PORT}/"
    print(address,flush=True)
    if "--no-browser" not in sys.argv: webbrowser.open(address)
    server.serve_forever()
