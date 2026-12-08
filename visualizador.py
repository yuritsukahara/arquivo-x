import re
import secrets
import sqlite3
import threading
import webbrowser
from contextlib import closing
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from string import Template
from urllib.parse import parse_qs, urlencode, urlsplit

from arquivo import ROOT


TEMPLATE = Template((ROOT / "visualizador.html").read_text(encoding="utf-8"))
TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
         ".gif": "image/gif", ".avif": "image/avif", ".mp4": "video/mp4", ".mov": "video/quicktime",
         ".webm": "video/webm"}
METRICS = ("curtidas", "respostas", "reposts", "citacoes", "visualizacoes")
LABELS = ("curtidas", "respostas", "reposts", "citações", "visualizações")
PAGE_SIZE = 20


def card(row, media):
    parts = []
    for key, name in media:
        mime = TYPES.get(Path(name).suffix.lower(), "")
        url = f"midia/{key}"
        if mime.startswith("image/"):
            parts.append(f'<a href="{url}"><img src="{url}" loading="lazy" alt="{escape(name)}"></a>')
        elif mime.startswith("video/"):
            parts.append(f'<video src="{url}" controls preload="metadata" aria-label="{escape(name)}"></video>')
    counts = "".join(f"<span>{row[k]} {label}</span>" for k, label in zip(METRICS, LABELS) if row[k] is not None)
    date = escape(row["data"] or "Data indisponível")
    return (f'<article><div class="meta"><span>{date}</span><span class="status">{escape(row["estado"])}</span></div>'
            f'<p class="body">{escape(row["texto"])}</p>'
            + (f'<div class="media">{"".join(parts)}</div>' if parts else "")
            + (f"<footer>{counts}</footer>" if counts else "") + "</article>")


def render(db, params):
    q = params.get("q", [""])[0][:240].strip()
    state = params.get("estado", [""])[0]
    raw_page = params.get("p", ["1"])[0]
    page = int(raw_page) if re.fullmatch(r"[0-9]{1,9}", raw_page) else 1
    account = db.execute("SELECT nome FROM conta").fetchone()
    states = [r[0] for r in db.execute("SELECT DISTINCT estado FROM tweets ORDER BY estado")]
    db.create_function("casefold", 1, str.casefold, deterministic=True)
    filters = " WHERE ( ?='' OR instr(casefold(texto),?)>0 ) AND ( ?='' OR estado=? )"
    args = (q, q.casefold(), state, state)
    count = db.execute("SELECT count(*) FROM tweets" + filters, args).fetchone()[0]
    pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(1, min(page, pages))
    rows = db.execute("SELECT *,strftime('%d/%m/%Y · %H:%M',publicado_em,'unixepoch','localtime') AS data FROM tweets"
                      + filters + " ORDER BY publicado_em DESC,length(id) DESC,id DESC LIMIT ? OFFSET ?",
                      (*args, PAGE_SIZE, (page - 1) * PAGE_SIZE))
    posts = []
    for row in rows:
        media = db.execute("SELECT rowid,nome FROM midias WHERE tweet_id=? ORDER BY nome", (row["id"],))
        posts.append(card(row, media))
    if not posts:
        title, detail = ("Nenhuma publicação encontrada", "Ajuste a busca ou limpe os filtros.") if q or state else (
            "Arquivo vazio", "No terminal, escolha [1] Importar arquivo ZIP. Depois, atualize esta página.")
        posts.append(f'<section class="empty"><h2>{title}</h2><p>{detail}</p></section>')
    options = '<option value="">Todos os estados</option>'
    for s in states:
        selected = " selected" if s == state else ""
        options += f'<option value="{escape(s)}"{selected}>{escape(s)}</option>'
    links = []
    for n, label in ((page - 1, "Anterior"), (page + 1, "Próxima")):
        if 1 <= n <= pages:
            href = escape(urlencode({"q": q, "estado": state, "p": n}))
            links.append(f'<a href="?{href}">{label}</a>')
    return TEMPLATE.substitute(account="@" + escape(account[0]) if account else "Banco local",
        options=options, query=escape(q), clear='<a href="./">Limpar filtros</a>' if q or state else "",
        summary=f"{count} publicações · Página {page} de {pages}", posts="".join(posts),
        pages='<nav class="page" aria-label="Paginação">' + " ".join(links) + "</nav>" if links else "")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; font-src 'self'; img-src 'self'; media-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        super().end_headers()

    def do_GET(self):
        target = urlsplit(self.path)
        base = self.server.base
        if self.headers.get("Host") != self.server.authority or not target.path.startswith(base):
            return self.send_error(404)
        route = target.path[len(base):]
        try:
            if route == "InterVariable.woff2":
                data = (ROOT / "InterVariable.woff2").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "font/woff2")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            with closing(sqlite3.connect(self.server.database, uri=True)) as db:
                db.row_factory = sqlite3.Row
                if route == "":
                    data = render(db, parse_qs(target.query)).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                elif match := re.fullmatch(r"midia/([0-9]{1,18})", route):
                    self.media(db, int(match[1]))
                else:
                    self.send_error(404)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except sqlite3.Error:
            self.send_error(503, "Banco local indisponivel")

    def media(self, db, key):
        row = db.execute("SELECT nome,length(arquivo) FROM midias WHERE rowid=?", (key,)).fetchone()
        if not row or not (mime := TYPES.get(Path(row[0]).suffix.lower())):
            return self.send_error(404)
        size = row[1]
        start, stop = 0, size - 1
        requested = self.headers.get("Range")
        if requested:
            match = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", requested)
            if match and (match[1] or match[2]):
                start = int(match[1]) if match[1] else max(0, size - int(match[2]))
                if match[1] and match[2]:
                    stop = min(stop, int(match[2]))
            else:
                start = size
            if start > stop:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
        self.send_response(206 if requested else 200)
        self.send_header("Content-Type", mime)
        self.send_header("Accept-Ranges", "bytes")
        if requested:
            self.send_header("Content-Range", f"bytes {start}-{stop}/{size}")
        remaining = stop - start + 1
        self.send_header("Content-Length", str(remaining))
        self.end_headers()
        with db.blobopen("midias", "arquivo", key, readonly=True) as blob:
            blob.seek(start)
            while remaining:
                data = blob.read(min(remaining, 256 * 1024))
                if not data:
                    break
                self.wfile.write(data)
                remaining -= len(data)


class Viewer(ThreadingHTTPServer):
    def __init__(self, path):
        super().__init__(("127.0.0.1", 0), Handler)
        self.database = path.resolve().as_uri() + "?mode=ro"
        self.authority = f"127.0.0.1:{self.server_port}"
        self.base = "/" + secrets.token_urlsafe(24) + "/"
        self.url = f"http://{self.authority}{self.base}"
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def open(self):
        webbrowser.open(self.url)
        print("Visualizador local:", self.url)
        print("Mantenha o Arquivo X aberto. Atualize a página para consultar as últimas alterações.")
