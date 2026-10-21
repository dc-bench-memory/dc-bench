#!/usr/bin/env python3
"""
A CPU embedding endpoint, for the memory methods that retrieve.

    python embed_server.py [--port 8003] [--model sentence-transformers/all-MiniLM-L6-v2]
    POST /embed  {"texts": ["...", ...]}  ->  {"vectors": [[...], ...], "dim": 384}

WHY THIS EXISTS RATHER THAN A DEPENDENCY. Three conditions need embeddings --
`dense` retrieval, Mem0's extraction store, A-MEM's note linking -- and the
obvious route is sentence-transformers. It is not installed here, the GPUs are
full, and the serving environment is pinned and must not be disturbed. But
all-MiniLM-L6-v2 is an ordinary BERT encoder, and what sentence-transformers
does with it is exactly mean pooling over the attention mask followed by L2
normalisation. That is the twelve lines below, on `transformers`, which IS
installed. So the method stays faithful to the published configuration without
adding anything to the environment.

CPU on purpose: the two A40s we hold are serving the reader and the actor, and
MiniLM on 96 cores clears this workload in minutes.
"""
import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import torch
from transformers import AutoModel, AutoTokenizer

MODEL = None
TOK = None
LOCK = threading.Lock()
MAX_LEN = 512          # MiniLM's own limit; longer chunks are truncated, as upstream


def encode(texts, batch=64):
    """Mean-pooled, L2-normalised embeddings -- the sentence-transformers recipe."""
    out = []
    for i in range(0, len(texts), batch):
        chunk = texts[i:i + batch]
        enc = TOK(chunk, padding=True, truncation=True, max_length=MAX_LEN,
                  return_tensors="pt")
        with torch.no_grad():
            hidden = MODEL(**enc).last_hidden_state          # (b, t, d)
        mask = enc["attention_mask"].unsqueeze(-1).float()   # (b, t, 1)
        pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1e-9)
        pooled = torch.nn.functional.normalize(pooled, p=2, dim=1)
        out.extend(pooled.tolist())
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass                                                  # quiet

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.rstrip("/") in ("", "/health"):
            self._send(200, {"ok": True, "dim": MODEL.config.hidden_size})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path.rstrip("/") != "/embed":
            return self._send(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length", 0))
            texts = json.loads(self.rfile.read(n))["texts"]
            if not isinstance(texts, list):
                raise ValueError("texts must be a list")
        except Exception as e:
            return self._send(400, {"error": str(e)})
        # one model, many threads: serialise, since a BERT forward is already
        # parallel across cores and concurrent batches only thrash them
        with LOCK:
            vecs = encode(texts)
        self._send(200, {"vectors": vecs, "dim": len(vecs[0]) if vecs else 0})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8003)
    ap.add_argument("--model", default="sentence-transformers/all-MiniLM-L6-v2")
    ap.add_argument("--threads", type=int, default=16)
    a = ap.parse_args()
    global MODEL, TOK
    torch.set_num_threads(a.threads)
    TOK = AutoTokenizer.from_pretrained(a.model)
    MODEL = AutoModel.from_pretrained(a.model).eval()
    print(f"embedding {a.model} on cpu, dim {MODEL.config.hidden_size}, port {a.port}",
          flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
