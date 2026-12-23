"""Standalone synthetic localhost control. No private data, source or model assets."""
import concurrent.futures
import hashlib
import http.client
import json
import multiprocessing as mp
import os
import platform
import random
import resource
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SIZE = 31_444_685
BLOCK = 65_536
SEED = 20261223
RATE = 2.0
COUNT = 300


def synthetic():
    return random.Random(SEED).randbytes(SIZE)


def cpu():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return {"cpu_s": r.ru_utime + r.ru_stime, "rss_hwm_mib": r.ru_maxrss / 1024}


class Check:
    def __init__(self, expected, header):
        self.expected = expected
        self.header = header
        self.hash = hashlib.sha256()
        self.ref_hash = hashlib.sha256(expected).hexdigest()
        self.offset = 0
        self.bad = set()
    def feed(self, chunk):
        self.hash.update(chunk)
        start = self.offset
        end = start + len(chunk)
        # Direct byte compare, separate from incremental SHA. Report only canonical block offsets.
        if chunk != self.expected[start:end]:
            pos = start
            while pos < end:
                segment_end = min(end, (pos // BLOCK + 1) * BLOCK)
                if chunk[pos-start:segment_end-start] != self.expected[pos:segment_end]:
                    self.bad.add((pos // BLOCK) * BLOCK)
                pos = segment_end
        self.offset = end
    def result(self):
        return {"actual_bytes": self.offset, "declared_expected_bytes": SIZE,
                "header_match_reference": self.header == self.ref_hash,
                "stream_sha_match_header": self.hash.hexdigest() == self.header,
                "byte_compare_match": self.offset == SIZE and not self.bad,
                "mismatched_block_offsets": sorted(self.bad), **cpu()}


def raw_server(queue):
    expected = synthetic()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def reply(self, data):
            body = json.dumps(data, separators=(",", ":")).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers(); self.wfile.write(body)
        def do_GET(self): self.reply({"ready": True})
        def do_POST(self):
            remaining = int(self.headers['Content-Length'])
            c = Check(expected, self.headers['X-Synthetic-Sha256'])
            while remaining:
                chunk = self.rfile.read(min(262144, remaining))
                if not chunk: break
                c.feed(chunk); remaining -= len(chunk)
            self.reply(c.result())
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    queue.put(server.server_port)
    server.serve_forever()


def h11_server(queue):
    import uvicorn
    expected = synthetic()
    async def app(scope, receive, send):
        if scope['type'] != 'http': return
        if scope['method'] == 'GET':
            response = {"ready": True}
        else:
            headers = {k.decode(): v.decode() for k, v in scope['headers']}
            c = Check(expected, headers['x-synthetic-sha256'])
            while True:
                msg = await receive()
                if msg['type'] != 'http.request': break
                c.feed(msg.get('body', b''))
                if not msg.get('more_body', False): break
            response = c.result()
        raw = json.dumps(response, separators=(',', ':')).encode()
        await send({'type':'http.response.start','status':200,'headers':[(b'content-type',b'application/json'),(b'content-length',str(len(raw)).encode())]})
        await send({'type':'http.response.body','body':raw})
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(('127.0.0.1', 0)); sock.listen(128)
    queue.put(sock.getsockname()[1])
    uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', http='h11', lifespan='off', log_level='warning', access_log=False)).run(sockets=[sock])


def call(port, payload, index):
    begin = time.perf_counter()
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=15)
    try:
        if payload is None:
            conn.request('GET', '/health')
        else:
            # Rehash the exact same immutable object for every actual send.
            asserted = hashlib.sha256(payload).hexdigest()
            conn.request('POST','/check',body=payload,headers={'X-Synthetic-Sha256':asserted})
        r = conn.getresponse(); obj=json.loads(r.read(16384))
        return {**obj,'index':index,'http':r.status,'wall_s':time.perf_counter()-begin}
    finally:
        conn.close()


def phase(name, target):
    queue=mp.Queue(); process=mp.Process(target=target,args=(queue,)); process.start()
    try:
        port=queue.get(timeout=20)
        deadline=time.monotonic()+15
        while True:
            try:
                if call(port,None,-1)['ready']: break
            except (OSError, http.client.HTTPException): pass
            if time.monotonic()>deadline: raise RuntimeError('server readiness')
            time.sleep(.1)
        payload=synthetic(); stop=threading.Event(); rows=[]; lock=threading.Lock()
        before=cpu(); start=time.monotonic(); submitted=0
        def worker(i):
            try:
                row=call(port,payload,i)
                ok=(row['http']==200 and row['actual_bytes']==SIZE and row['header_match_reference'] and row['stream_sha_match_header'] and row['byte_compare_match'] and not row['mismatched_block_offsets'])
                row['ok']=bool(ok)
            except Exception as exc:
                row={'index':i,'ok':False,'error':type(exc).__name__}
            with lock: rows.append(row)
            if not row['ok']: stop.set()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            for i in range(COUNT):
                wait=max(0,start+i/RATE-time.monotonic())
                if stop.wait(wait): break
                pool.submit(worker,i); submitted+=1
        elapsed=time.monotonic()-start; after=cpu()
        good=[r for r in rows if r['ok']]
        lat=sorted(r['wall_s'] for r in good)
        server_cpu=max((r.get('cpu_s',0) for r in rows),default=0)
        report={'protocol':name,'planned':COUNT,'submitted':submitted,'success':len(good),'not_ok':len(rows)-len(good),'offered_rps':RATE,'wall_s':elapsed,'client_cpu_s':after['cpu_s']-before['cpu_s'],'client_rss_hwm_mib':after['rss_hwm_mib'],'server_cpu_s_lifetime':server_cpu,'server_rss_hwm_mib':max((r.get('rss_hwm_mib',0) for r in rows),default=0),'success_p95_s':lat[(len(lat)*95+99)//100-1] if lat else None,'failures':[r for r in rows if not r['ok']]}
        print(json.dumps(report),flush=True)
        return report
    finally:
        process.terminate(); process.join(5)
        if process.is_alive(): process.kill(); process.join(5)
        queue.close(); queue.join_thread()

if __name__=='__main__':
    result={'environment':{'os':platform.system(),'kernel':platform.release(),'machine':platform.machine(),'logical_cpus':os.cpu_count(),'cpu_affinity':len(os.sched_getaffinity(0)),'python':platform.python_version()},'synthetic_bytes':SIZE,'block_bytes':BLOCK,'seed':SEED,'phases':[]}
    for name,target in [('stdlib_raw_http',raw_server),('uvicorn_h11_ASGI',h11_server)]:
        result['phases'].append(phase(name,target))
        Path('cloud_loopback_synthetic_report.json').write_text(json.dumps(result,indent=2)+'\n')
        if result['phases'][-1]['not_ok']: break
    print('Finished synthetic localhost control; children joined.',flush=True)
