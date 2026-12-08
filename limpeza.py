import math
import re
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from playwright.sync_api import TimeoutError as BrowserTimeout, sync_playwright

from arquivo import ROOT


def prepare(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS ritmo (
            chave INTEGER PRIMARY KEY CHECK (chave=1), desde INTEGER NOT NULL DEFAULT 0,
            falhas INTEGER NOT NULL DEFAULT 0, retomar REAL NOT NULL DEFAULT 0
        );
        INSERT OR IGNORE INTO ritmo(chave) VALUES (1);
        CREATE TABLE IF NOT EXISTS pausas (momento REAL, confirmadas INTEGER, segundos INTEGER, motivo TEXT);
    """)


def server_delay(headers, now):
    seconds = []
    retry = headers.get("retry-after", "")
    if retry.isdigit():
        seconds.append(int(retry))
    elif retry:
        try:
            seconds.append(parsedate_to_datetime(retry).timestamp() - now)
        except (ValueError, TypeError, OverflowError):
            pass
    reset = headers.get("x-rate-limit-reset", "")
    if reset.isdigit():
        seconds.append(int(reset) - now)
    return math.ceil(max([0, *seconds]))


def pause(db, reason, headers):
    now = time.time()
    successes, failures = db.execute("SELECT desde,falhas FROM ritmo").fetchone()
    delay = max(server_delay(headers, now), min(86400, 900 * 2 ** min(failures, 7)))
    with db:
        db.execute("INSERT INTO pausas VALUES (?,?,?,?)", (now, successes, delay, reason))
        db.execute("UPDATE ritmo SET desde=0, falhas=falhas+1, retomar=?", (now + delay,))
    print(f"\n{reason}. Exclusões confirmadas desde a última pausa: {successes}.")


def countdown(db):
    until, = db.execute("SELECT retomar FROM ritmo").fetchone()
    while (left := math.ceil(until - time.time())) > 0:
        hours, tail = divmod(left, 3600)
        minutes, seconds = divmod(tail, 60)
        print(f"\rPróxima tentativa em {hours:02}:{minutes:02}:{seconds:02}  ", end="", flush=True)
        time.sleep(1)
    if until:
        print()


def report(db):
    for state, n in db.execute("SELECT estado, count(*) FROM tweets GROUP BY estado"):
        print(f"{state}: {n}")
    series, = db.execute("SELECT desde FROM ritmo").fetchone()
    print(f"Confirmadas na sequência atual: {series}")
    samples = db.execute("SELECT confirmadas,motivo,momento FROM pausas ORDER BY rowid DESC LIMIT 5").fetchall()
    for n, reason, stamp in samples:
        print(datetime.fromtimestamp(stamp).strftime("%d/%m %H:%M"), f"— {n} antes da pausa ({reason})")
    observed = db.execute("SELECT min(confirmadas),max(confirmadas) FROM pausas WHERE confirmadas>0 AND motivo='Limite informado pelo X'").fetchone()
    if observed[0] is not None:
        print(f"Capacidade observada antes de limites explícitos: {observed[0]} a {observed[1]} exclusões por sequência.")


LABELS = {"curtidas": r"curtidas?|likes?", "reposts": r"reposts?",
          "citacoes": r"citaç(?:ão|ões)|quotes?", "respostas": r"respostas?|repl(?:y|ies)",
          "visualizacoes": r"visualizaç(?:ão|ões)|views?"}


def read_counts(group_label):
    counts = {}
    for field, label in LABELS.items():
        match = re.search(r"(?:^|,\s*)(\d+(?:[.,\s]\d{3})*)\s+(?:" + label + r")\b", group_label, re.I)
        if match:
            counts[field] = int(re.sub(r"\D", "", match[1]))
    return counts


def same_post_response(response, tid):
    req = response.request
    if urlsplit(response.url).hostname != "x.com" or not urlsplit(response.url).path.endswith("/DeleteTweet") or req.method != "POST":
        return False
    try:
        return str(req.post_data_json["variables"]["tweet_id"]) == tid
    except (ValueError, KeyError, TypeError):
        return False


def load_post(page, account, tid):
    page.goto(f"https://x.com/{account}/status/{tid}", wait_until="domcontentloaded")
    post = page.get_by_role("article").filter(has=page.locator(f'a[href="/{account}/status/{tid}"] time'))
    missing = page.get_by_text(re.compile(r"^(?:(?:Hmm|Hum)[.…, ]*)?(?:Esta página não existe|This page doesn.t exist|Este post (?:foi excluído|não existe)|This (?:Post|Tweet) (?:was deleted|doesn.t exist))", re.I))
    post.first.or_(missing.first).first.wait_for(timeout=20000)
    if post.count() == 0 and missing.first.is_visible():
        return None
    if post.count() != 1:
        raise RuntimeError("O X não identificou o post de forma inequívoca.")
    return post


def process(db, page, account, tid):
    post = load_post(page, account, tid)
    if not page.locator(f'nav a[href="/{account}"]').filter(visible=True).count():
        raise RuntimeError("Confira o login de @" + account + " na janela da ferramenta.")
    if post is None:
        with db:
            db.execute("UPDATE tweets SET estado='ausente no X' WHERE id=?", (tid,))
        return
    for group in post.get_by_role("group").all():
        counts = read_counts(group.get_attribute("aria-label") or "")
        if counts:
            with db:
                for field, value in counts.items():
                    db.execute(f"UPDATE tweets SET {field}=? WHERE id=?", (value, tid))
            break
    post.get_by_role("button", name=re.compile(r"^(Mais|More)$")).click()
    page.get_by_role("menuitem", name=re.compile(r"^(Excluir|Delete)$")).click()
    button = page.get_by_role("alertdialog").get_by_role("button", name=re.compile(r"^(Excluir|Delete)$"))
    with db:
        db.execute("UPDATE tweets SET estado='verificar' WHERE id=?", (tid,))
    try:
        with page.expect_response(lambda r: same_post_response(r, tid), timeout=20000) as event:
            button.click()
        res = event.value
        try:
            body = res.json()
        except Exception:
            body = {}
        errors = body.get("errors") or []
        if res.status == 429 or any(e.get("code") == 88 for e in errors):
            pause(db, "Limite informado pelo X", res.headers)
            return
        if res.status in (401, 403) or errors:
            raise RuntimeError(f"O X recusou a ação (HTTP {res.status}, códigos {[e.get('code') for e in errors]}).")
        if not res.ok or not isinstance((body.get("data") or {}).get("delete_tweet"), dict):
            pause(db, "Resposta de exclusão inconclusiva", {})
            return
        if load_post(page, account, tid) is not None:
            pause(db, "Post ainda visível", {})
            return
    except BrowserTimeout:
        pause(db, "Confirmação inconclusiva", {})
        return
    with db:
        db.execute("UPDATE tweets SET estado='excluído' WHERE id=?", (tid,))
        db.execute("UPDATE ritmo SET desde=desde+1,falhas=0,retomar=0")
    total, = db.execute("SELECT count(*) FROM tweets WHERE estado='excluído'").fetchone()
    print(f"Exclusão confirmada: {tid} | Total confirmado: {total}", flush=True)


def clean(db):
    if not db.execute("SELECT 1 FROM tweets WHERE estado IN ('pronto','verificar') LIMIT 1").fetchone():
        print("Nenhum tweet arquivado aguardando exclusão.")
        return
    account, = db.execute("SELECT nome FROM conta").fetchone()
    if input(f"Para excluir os posts arquivados, digite @{account}: ").strip() != "@" + account:
        return
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(str(ROOT / "perfil-chrome"), channel="chrome", headless=False, locale="pt-BR")
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto("https://x.com/home", wait_until="domcontentloaded")
            input("Confira o login no Chrome da ferramenta e pressione Enter. Ctrl+C interrompe. ")
            while row := db.execute("SELECT id FROM tweets WHERE estado IN ('pronto','verificar') ORDER BY (estado='verificar') DESC,length(id) DESC,id DESC LIMIT 1").fetchone():
                countdown(db)
                process(db, page, account, row[0])
        finally:
            ctx.close()
