import json
import re
import sqlite3
import zipfile
from collections import defaultdict
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent
FIELDS = {"curtidas": "favorite_count", "reposts": "retweet_count",
          "respostas": "reply_count", "citacoes": "quote_count", "visualizacoes": "view_count"}


def connect(path=ROOT / "tweets.sqlite3"):
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS conta (chave INTEGER PRIMARY KEY CHECK(chave=1), nome TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tweets (
            id TEXT PRIMARY KEY, texto TEXT NOT NULL, curtidas INTEGER, reposts INTEGER,
            respostas INTEGER, citacoes INTEGER, visualizacoes INTEGER,
            estado TEXT NOT NULL DEFAULT 'pronto'
        );
        CREATE TABLE IF NOT EXISTS midias (
            tweet_id TEXT NOT NULL REFERENCES tweets(id), nome TEXT NOT NULL,
            arquivo BLOB NOT NULL, PRIMARY KEY (tweet_id, nome)
        );
    """)
    if "publicado_em" not in {r[1] for r in db.execute("PRAGMA table_info(tweets)")}:
        db.execute("ALTER TABLE tweets ADD COLUMN publicado_em INTEGER")
    return db


def records(z, name):
    raw = z.read(name).decode("utf-8-sig").strip()
    raw = re.sub(r"^window\.YTD\.[\w.]+\s*=\s*", "", raw)
    return json.loads(raw.removesuffix(";").strip())


def number(value):
    return int(value) if re.fullmatch(r"[0-9]+", str(value)) else None


def publication_time(value):
    if not isinstance(value, str):
        return None
    for parse in (datetime.fromisoformat, parsedate_to_datetime):
        try:
            stamp = parse(value)
            if stamp.tzinfo is not None:
                return int(stamp.timestamp())
        except (TypeError, ValueError, OverflowError, OSError):
            continue
    return None


def import_zip(db, path):
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        accounts = [n for n in names if re.search(r"(?:^|/)data/account\.js$", n)]
        if len(accounts) != 1:
            raise ValueError("Escolha o ZIP oficial completo, com data/account.js.")
        prefix = accounts[0][:-len("account.js")]
        owners = records(z, accounts[0])
        account = owners[0]["account"]["username"].lower() if len(owners) == 1 else ""
        if not re.fullmatch(r"[a-z0-9_]{1,15}", account):
            raise ValueError("Conta inválida no arquivo.")
        parts = [n for n in names if re.fullmatch(re.escape(prefix) + r"tweets?(?:-part\d+)?\.js", n)]
        if not parts:
            raise ValueError("Arquivo de tweets ausente no ZIP.")
        with db:
            db.execute("INSERT OR IGNORE INTO conta VALUES (1,?)", (account,))
            if db.execute("SELECT nome FROM conta").fetchone()[0] != account:
                raise ValueError("O banco já pertence a outra conta.")
        files = defaultdict(list)
        for item in z.infolist():
            found = re.fullmatch(re.escape(prefix) + r"tweets?_media/(\d+)-([^/]+)", item.filename)
            if found and item.file_size:
                files[found[1]].append(item)
        for part in sorted(parts):
            for row in records(z, part):
                tw = row["tweet"]
                tid = str(tw.get("id_str") or tw["id"])
                if not re.fullmatch(r"[0-9]+", tid):
                    raise ValueError("Identificador de tweet inválido.")
                body = tw.get("full_text", tw.get("text"))
                if not isinstance(body, str):
                    raise ValueError("Texto ausente no tweet " + tid)
                if tw.get("retweeted_status") or re.match(r"^RT @\w+:", body):
                    continue
                media = (tw.get("extended_entities") or tw.get("entities") or {}).get("media", [])
                attachments = files[tid]
                videos = sum(m.get("type") in ("video", "animated_gif") for m in media)
                video_files = sum(x.filename.lower().endswith((".mp4", ".mov", ".webm")) for x in attachments)
                images = sum(x.filename.lower().endswith((".jpeg", ".jpg", ".png", ".webp", ".gif", ".avif")) for x in attachments)
                missing = video_files < videos or images < len(media) - videos
                counts = [number(tw.get(field)) for field in FIELDS.values()]
                with db:
                    db.execute("""
                        INSERT INTO tweets (id,texto,curtidas,reposts,respostas,citacoes,visualizacoes,estado,publicado_em)
                        VALUES (?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(id) DO UPDATE SET publicado_em=coalesce(excluded.publicado_em,tweets.publicado_em),
                        estado=CASE WHEN tweets.estado IN
                        ('pronto','falta mídia') THEN excluded.estado ELSE tweets.estado END
                    """, (tid, body, *counts, "falta mídia" if missing else "pronto", publication_time(tw.get("created_at"))))
                    for item in attachments:
                        name = Path(item.filename).name
                        if db.execute("SELECT 1 FROM midias WHERE tweet_id=? AND nome=?", (tid, name)).fetchone():
                            continue
                        rowid = db.execute("INSERT INTO midias VALUES (?,?,zeroblob(?))",
                                           (tid, name, item.file_size)).lastrowid
                        with z.open(item) as src, db.blobopen("midias", "arquivo", rowid) as dest:
                            while chunk := src.read(1024 * 1024):
                                dest.write(chunk)
