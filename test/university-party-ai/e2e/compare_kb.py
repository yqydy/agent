"""Run two isolated local KB servers on the same public fixtures. No API keys required."""
import argparse
import hashlib
import json
import math
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
PROJECT = ROOT / 'project/university-party-ai'
DIM = 512
# Require both the source ID and these exact anchors in a single returned chunk.
ANCHORS = {
    'Q19': ['网上办事大厅', '党员组织关系转出'], 'Q20': ['7月10日', '7月17日'],
    'Q21': ['7月4日', '7月14日'], 'Q22': ['保留组织关系申请表', '暂时没有'],
    'Q23': ['特殊转接', '回执'], 'Q24': ['纸质介绍信管理'],
    'Q25': ['9月15日', '纸质版和电子版'], 'Q26': ['暂留申请审批表', '7月10日'],
    'Q27': ['7月12日'], 'Q28': ['6月20日'], 'Q29': ['入党材料自带', '密封'],
    'Q34': ['第三十三条', '预备党员转正的手续'],
}


def vector(text):
    """Signed character bigram hashing, a deterministic control, not a semantic model."""
    v = [0] * DIM
    for i in range(max(1, len(text) - 1)):
        key = hashlib.blake2s(text[i:i+2].encode(), digest_size=4).digest()
        v[int.from_bytes(key[:2], 'little') % DIM] += 1 if key[2] % 2 else -1
    norm = math.sqrt(sum(x*x for x in v)) or 1
    return [x / norm for x in v]


def bge_encoder(path):
    """Xenova/bge-small-zh-v1.5 quantized ONNX, CLS pooling, CPU only."""
    import onnxruntime as ort
    from tokenizers import Tokenizer

    model = path / 'model_quantized.onnx'
    if hashlib.sha256(model.read_bytes()).hexdigest() != '15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc':
        raise ValueError('Unexpected BGE weights')
    tokenizer = Tokenizer.from_file(str(path / 'tokenizer.json'))
    tokenizer.enable_truncation(max_length=512)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(model), options, providers=['CPUExecutionProvider'])

    def encode(text):
        ids = np.array([tokenizer.encode(text).ids], dtype=np.int64)
        inputs = dict(input_ids=ids, attention_mask=np.ones_like(ids), token_type_ids=np.zeros_like(ids))
        cls = session.run(None, inputs)[0][0, 0]
        return (cls / np.linalg.norm(cls)).tolist()
    return encode


class Embed(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        texts = request['input']
        if isinstance(texts, str):
            texts = [texts]
        data = [dict(index=i, embedding=self.server.encode(t), object='embedding') for i, t in enumerate(texts)]
        self.server.calls.append(len(texts))
        body = json.dumps(dict(data=data, model=request['model'], object='list')).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def server(kind, runtime, directory):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = str(sock.getsockname()[1])
    if kind == 'lite':
        cwd = runtime
        command = [str(runtime / 'WeKnora-lite.exe')]
        template = (runtime.parent / 'config/.env.lite.example').read_text(encoding='utf-8')
        envfile = directory / '.env.lite'
        envfile.write_text(template.replace('REPLACE_AES_KEY', secrets.token_hex(16))
                           .replace('REPLACE_JWT_SECRET', secrets.token_hex(32)), encoding='utf-8')
        db = directory / 'weknora.db'
        env = dict(SERVER_HOST='127.0.0.1', SERVER_PORT=port, ENV_FILE=str(envfile),
                   DB_PATH=str(db), DB_DRIVER='sqlite', RETRIEVE_DRIVER='sqlite',
                   STORAGE_TYPE='local', LOCAL_STORAGE_BASE_DIR=str(directory / 'files'),
                   WEKNORA_WEB_DIR=str(runtime / 'web'), LOG_PATH=str(directory / 'lite.log'),
                   SSRF_WHITELIST_EXTRA='127.0.0.1', GIN_MODE='release', LOG_LEVEL='warn')
        health = '/health'
    else:
        cwd = PROJECT / 'backend'
        command = [sys.executable, '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', port]
        db = directory / 'party-ai.sqlite'
        env = dict(PARTY_AI_PORT=port, PARTY_AI_DB_PATH=str(db), PARTY_AI_DATA_DIR=str(directory))
        health = '/api/models'
    log = directory / 'process.log'
    with log.open('w') as output, httpx.Client(base_url='http://127.0.0.1:' + port,
                                              trust_env=False, timeout=30) as client:
        process = subprocess.Popen(command, cwd=cwd, env={**os.environ, **env},
                                   stdout=output, stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            for _ in range(300):
                if process.poll() is not None:
                    raise RuntimeError(f'{kind} startup failed: {log.read_text(errors="replace")[-600:]}')
                try:
                    if client.get(health).is_success:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(.1)
            else:
                raise TimeoutError(kind)
            yield client, db
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=15)
            # The Windows venv launcher can finish before its child closes the log.
            output.close()
            for _ in range(100):
                try:
                    log.unlink(missing_ok=True)
                    break
                except PermissionError:
                    time.sleep(.05)


def prepare(client, lite, endpoint, docs, name):
    def post(path, data):
        r = client.post('/api/v1/' + path, json=data)
        if not r.is_success:
            raise RuntimeError((path, r.status_code, r.text[:350]))
        return r.json()

    options = dict(vector_enabled=True, keyword_enabled=True, wiki_enabled=False, graph_enabled=False)
    config = dict(name='compare', chunking_config=dict(chunk_size=512, chunk_overlap=50))
    if lite:
        creds = dict(email='compare@example.com', password='Aa1!'+secrets.token_hex(14))
        post('auth/register', dict(**creds, username='compare'))
        client.headers['Authorization'] = 'Bearer ' + post('auth/login', creds)['token']
        model = post('models', dict(name=name, type='Embedding', source='remote',
                     parameters=dict(provider='openai', base_url=endpoint, api_key='unused',
                     embedding_parameters=dict(dimension=DIM, truncate_prompt_tokens=2048))))['data']
        kb = post('knowledge-bases', dict(**config, type='document', embedding_model_id=model['id'],
                  indexing_strategy=options, storage_provider_config=dict(provider='local')))['data']
    else:
        model = client.post('/api/models', json=dict(name=name, type='embedding',
            model_name=name, base_url=endpoint, dimension=DIM)).raise_for_status().json()
        kb = client.post('/api/kbs', json=dict(**config, embedding_model_id=model['id'],
                         indexing_config=options)).raise_for_status().json()
    kid = kb['id']
    source_map = {}
    start = time.perf_counter()
    for title, content in docs.items():
        payload = dict(title=title, content=content)
        if lite:
            result = post(f'knowledge-bases/{kid}/knowledge/manual', dict(**payload, status='publish'))['data']
        else:
            result = client.post(f'/api/kbs/{kid}/documents/manual', json=payload).raise_for_status().json()
        source_map[result['id']] = title
    pending = set(source_map)
    while pending:
        if time.perf_counter() - start > 120:
            raise TimeoutError(pending)
        if lite:
            rows = [client.get('/api/v1/knowledge/' + did).raise_for_status().json()['data'] for did in pending]
        else:
            rows = client.get(f'/api/kbs/{kid}/documents').raise_for_status().json()
        for item in rows:
            if item['parse_status'] == 'failed':
                raise RuntimeError(item.get('error_message'))
            if item['parse_status'] == 'completed':
                pending.discard(item['id'])
        if pending:
            time.sleep(.1)
    return kid, source_map, round(time.perf_counter() - start, 2)


def measure(client, lite, kid, mapping, mode, questions, repeats, anchors):
    def query(text):
        common = dict(vector_threshold=.2, keyword_threshold=.3)
        if lite:
            result = client.post(f'/api/v1/knowledge-bases/{kid}/hybrid-search',
                json=dict(**common, query_text=text, match_count=5, disable_vector_match=mode=='keyword',
                          skip_context_enrichment=True)).raise_for_status().json()['data'] or []
        else:
            result = client.post('/api/retrieve-test', json=dict(**common, query=text, kb_ids=[kid],
                mode=mode, embedding_top_k=5, enable_rerank=False, enable_mmr=False,
                include_wiki=False, include_graph=False)).raise_for_status().json()['hits']
        return [(mapping[r['knowledge_id' if lite else 'doc_id']], r['content']) for r in result[:5]]

    for q in questions:
        query(q['question'])
    durations, rounds = [], []
    for _ in range(repeats):
        ranks = {}
        for q in questions:
            start = time.perf_counter()
            hits = query(q['question'])
            durations.append(1000*(time.perf_counter()-start))
            source = q['citations'][0]['sourceId']
            ranks[q['id']] = dict(
                source=next((i for i,(s,_) in enumerate(hits,1) if s == source), None),
                evidence=next((i for i,(s,t) in enumerate(hits,1) if s == source and
                               all(a in t for a in anchors[q['id']])), None),
                first=hits[0][0] if hits else None)
        rounds.append(ranks)
    durations.sort()
    def percentile(p):
        return round(durations[math.ceil(len(durations)*p)-1], 2)
    return dict(n=len(durations), p50=percentile(.5), p95=percentile(.95),
                latency_ms=[round(x, 2) for x in durations],
                rounds=[dict(first=sum(r['source']==1 for r in ranks.values()),
                             first_evidence=sum(r["evidence"]==1 for r in ranks.values()),
                             source=sum(bool(r['source']) for r in ranks.values()),
                             evidence=sum(bool(r['evidence']) for r in ranks.values())) for ranks in rounds],
                first_round=rounds[0])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--runtime', type=Path, required=True, help='WeKnora Lite package runtime directory')
    parser.add_argument('--extra', action='store_true', help='Also score the separate supplemental set')
    parser.add_argument('--repeats', type=int, default=5)
    parser.add_argument('--bge', type=Path, help='Directory containing tokenizer.json and model_quantized.onnx')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error('--repeats must be positive')
    docs = {p.stem: p.read_text(encoding='utf-8') for p in sorted((PROJECT/'content/ingest').glob('*.md'))}
    questions = json.loads(Path(__file__).with_name('questions.json').read_text(encoding='utf-8'))['questions']
    questions = [q for q in questions if q['id'] in ANCHORS]
    assert len(questions) == len(ANCHORS)
    for q in questions:
        assert all(a in docs[q['citations'][0]['sourceId']] for a in ANCHORS[q['id']]), q['id']
    sets = [('', questions, ANCHORS)]
    if args.extra:
        extras = json.loads(Path(__file__).with_name('extra_retrieval.json').read_text(encoding='utf-8'))
        supplemental = []
        anchors = {}
        for qid, question, source, terms in extras:
            assert all(term in docs[source] for term in terms), qid
            supplemental.append(dict(id=qid, question=question, citations=[dict(sourceId=source)]))
            anchors[qid] = terms
        sets.append(('extra_', supplemental, anchors))
    name = 'bge-small-zh-v1.5' if args.bge else 'signed-bigram-512'
    report = dict(documents=list(docs), vector=name, top_k=5, vector_threshold=.2, keyword_threshold=.3,
                  chunk_size=512, overlap=50, rerank=False, mmr=False)
    with ThreadingHTTPServer(('127.0.0.1', 0), Embed) as embed, ExitStack() as cleanup:
        embed.encode = bge_encoder(args.bge) if args.bge else vector
        embed.calls = []
        threading.Thread(target=embed.serve_forever, daemon=True).start()
        cleanup.callback(embed.shutdown)
        endpoint = f'http://127.0.0.1:{embed.server_port}/v1'
        for kind in ['lite', 'branch']:
            with tempfile.TemporaryDirectory() as temp, server(kind, args.runtime.resolve(), Path(temp)) as (client, db):
                embed.calls.clear()
                kid, mapping, seconds = prepare(client, kind=='lite', endpoint, docs, name)
                conn = sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)
                try:
                    chunks = conn.execute('SELECT count(*) FROM chunks').fetchone()[0]
                    children = conn.execute("SELECT count(*) FROM chunks WHERE chunk_type='child'").fetchone()[0] if kind == 'branch' else 0
                finally:
                    conn.close()
                report[kind] = dict(ingest_s=seconds, chunks=chunks, embedded=sum(embed.calls))
                if kind == 'branch':
                    report[kind].update(child_chunks=children, parent_chunks=chunks-children)
                print(kind, report[kind], flush=True)
                runs = [(prefix, mode, items, anchors) for prefix, items, anchors in sets
                        for mode in ('keyword', 'hybrid')]
                for prefix, mode, items, anchors in runs:
                    embed.calls.clear()
                    data = measure(client, kind=='lite', kid, mapping, mode, items, args.repeats, anchors)
                    data['embedded_including_warmup'] = sum(embed.calls)
                    if (mode == 'hybrid') != bool(embed.calls):
                        raise RuntimeError(f'Unexpected embedding activity in {mode} search')
                    report[kind][prefix + mode] = data
                    print(kind, prefix + mode, data['p50'], data['p95'], data['rounds'][0], flush=True)
                    args.output.parent.mkdir(parents=True, exist_ok=True)
                    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
