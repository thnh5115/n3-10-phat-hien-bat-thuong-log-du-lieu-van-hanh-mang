"""TLS-verified, bounded local OpenSearch smoke client; no credential output."""
import argparse
import base64
import json
import os
import ssl
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, HTTPSHandler, HTTPRedirectHandler, ProxyHandler, build_opener

INDEX = "n310-w08-smoke"
MARKER = "N310-W08-SYNTHETIC-SMOKE"
DOC_ID = "w08-offline-runner-smoke-001"
OWNER = "n310-w08-ops-runner-v1"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('redirect refused')



def _owned(result):
    return (isinstance(result, dict) and INDEX in result
            and result[INDEX].get('mappings', {}).get('_meta', {}).get('owner') == OWNER)


def _index():
    result = _request('GET', '/' + INDEX)
    if not _owned(result):
        raise ValueError('foreign or unmarked index; refusing access')
    return result


def _request(method, path, body=None):
    url = os.environ["N310_OPENSEARCH_URL"]
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.hostname not in ("localhost", "127.0.0.1", "::1")
            or parsed.username or parsed.password or parsed.path not in ('', '/')
            or parsed.query or parsed.fragment or parsed.port != 9200):
        raise ValueError("endpoint must be HTTPS loopback")
    if not path.startswith('/') or path.startswith('//'):
        raise ValueError('invalid request path')
    secret_path = os.environ["N310_OPENSEARCH_SECRET_FILE"]
    with open(secret_path, encoding="utf-8") as secret_file:
        password = secret_file.read().strip()
    if not password:
        raise ValueError('missing credentials')
    auth = base64.b64encode(("admin:" + password).encode()).decode()
    headers = {"Authorization": "Basic " + auth}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, separators=(",", ":")).encode()
    req = Request(url.rstrip("/") + path, data=data, headers=headers, method=method)
    context = ssl.create_default_context(cafile=os.environ["N310_OPENSEARCH_CA_FILE"])
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context), NoRedirect())
    with opener.open(req, timeout=10) as res:
        payload = res.read(1_000_001)
    if len(payload) > 1_000_000:
        raise ValueError('oversized response')
    return json.loads(payload)


def run(action):
    if action == "health":
        return _request("GET", "/_cluster/health")
    if action == "ensure-index":
        try:
            return _index()
        except HTTPError as exc:
            if exc.code != 404:
                raise
        mapping = {"settings": {"number_of_shards": 1, "number_of_replicas": 0},
                   "mappings": {"_meta": {"owner": OWNER}, "dynamic": "strict",
                                "properties": {"kind": {"type": "keyword"}, "marker": {"type": "keyword"}}}}
        result = _request("PUT", "/" + INDEX, mapping)
        if result.get('acknowledged') is not True:
            raise ValueError('index creation not acknowledged')
        return result
    if action == "put":
        _index()
        try:
            existing = _request('GET', f'/{INDEX}/_doc/{DOC_ID}')
        except HTTPError as exc:
            if exc.code != 404:
                raise
        else:
            if existing.get('found') and existing.get('_source') == {'kind': 'synthetic-local', 'marker': MARKER}:
                return {'result': 'already-owned'}
            raise ValueError('existing document is foreign; refusing overwrite')
        result = _request("PUT", f"/{INDEX}/_create/{DOC_ID}?refresh=true", {"kind": "synthetic-local", "marker": MARKER})
        if result.get('result') != 'created':
            raise ValueError('document creation not acknowledged')
        return result
    if action == "read":
        _index()
        result = _request("GET", f"/{INDEX}/_doc/{DOC_ID}")
        if result.get('found') is not True:
            raise ValueError('stored synthetic document missing')
        if result.get("_source") != {'kind': 'synthetic-local', 'marker': MARKER}:
            raise ValueError("stored synthetic marker mismatch")
        return {"found": result.get("found")}
    if action == "query":
        _index()
        result = _request("POST", f"/{INDEX}/_search", {"query": {"term": {"marker": MARKER}}, "size": 1})
        if result.get("hits", {}).get("total", {}).get("value") != 1:
            raise ValueError("synthetic search mismatch")
        return {"hits": 1}
    if action == "cleanup":
        _index()
        result = _request("DELETE", "/" + INDEX)
        if result.get('acknowledged') is not True:
            raise ValueError('index deletion not acknowledged')
        return result
    raise ValueError("unsupported action")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("health", "ensure-index", "put", "read", "query", "cleanup"))
    args = parser.parse_args()
    try:
        result = run(args.action)
    except (OSError, ValueError, KeyError, URLError, HTTPError, ssl.SSLError):
        parser.exit(1, "OpenSearch action failed (details suppressed)\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
