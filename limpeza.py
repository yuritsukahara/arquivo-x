import math
import os
import random
import re
import sys
import time
from calendar import monthrange
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from playwright.sync_api import TimeoutError as BrowserTimeout, sync_playwright

from arquivo import ROOT
from tui import header, note, select


def prepare(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS ritmo (
            chave INTEGER PRIMARY KEY CHECK (chave=1), desde INTEGER NOT NULL DEFAULT 0,
            falhas INTEGER NOT NULL DEFAULT 0, retomar REAL NOT NULL DEFAULT 0
        );
        INSERT OR IGNORE INTO ritmo(chave) VALUES (1);
        CREATE TABLE IF NOT EXISTS pausas (momento REAL, confirmadas INTEGER, segundos INTEGER, motivo TEXT);
        CREATE TABLE IF NOT EXISTS ultimo_periodo (
            chave INTEGER PRIMARY KEY CHECK(chave=1), inicio TEXT, fim TEXT
        );
    """)
    if "prazo_x" not in {row[1] for row in db.execute("PRAGMA table_info(ritmo)")}:
        with db:
            db.execute("ALTER TABLE ritmo ADD COLUMN prazo_x REAL NOT NULL DEFAULT 0")
            # Uma pausa antiga por limite explícito pode incluir um prazo do servidor.
            db.execute("""UPDATE ritmo SET prazo_x=retomar WHERE
                       (SELECT motivo FROM pausas ORDER BY rowid DESC LIMIT 1)='Limite informado pelo X'""")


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


def retry_delay(failures):
    ceiling = min(86400, 60 * 3 ** min(failures, 7))
    return random.randint(max(60, ceiling * 4 // 5), ceiling)


def pause(db, reason, headers):
    now = time.time()
    successes, failures = db.execute("SELECT desde,falhas FROM ritmo").fetchone()
    advised = server_delay(headers, now)
    delay = advised or retry_delay(failures)
    with db:
        db.execute("INSERT INTO pausas VALUES (?,?,?,?)", (now, successes, delay, reason))
        db.execute("UPDATE ritmo SET desde=0, falhas=falhas+1, retomar=?, prazo_x=?",
                   (now + delay, now + advised if advised else 0))
    print(f"\n{reason}. Exclusões confirmadas desde a última pausa: {successes}.")


def retry_key():
    import msvcrt
    if msvcrt.kbhit():
        key = msvcrt.getwch()
        if key in ("\x00", "\xe0"):
            msvcrt.getwch()
        elif key == "\x03":
            raise KeyboardInterrupt
        else:
            return key.lower() == "r"
    return False


def countdown(db):
    until, server_until = db.execute("SELECT retomar,prazo_x FROM ritmo").fetchone()
    interactive = os.name == "nt" and sys.stdin.isatty()
    while (left := math.ceil(until - time.time())) > 0:
        hours, tail = divmod(left, 3600)
        minutes, seconds = divmod(tail, 60)
        protected = time.time() < server_until
        hint = " · prazo informado pelo X" if protected else (" · [R] tentar agora" if interactive else "")
        print(f"\rPróxima tentativa em {hours:02}:{minutes:02}:{seconds:02}{hint}  ", end="", flush=True)
        if interactive and retry_key() and not protected:
            with db:
                db.execute("UPDATE ritmo SET retomar=0, prazo_x=0")
            print("\nRetentativa solicitada. Verificando o post.")
            return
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
        if res.status in (408, 500, 502, 503, 504):
            pause(db, f"Falha temporária HTTP {res.status}", res.headers)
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
        db.execute("UPDATE ritmo SET desde=desde+1,falhas=0,retomar=0,prazo_x=0")
    total, = db.execute("SELECT count(*) FROM tweets WHERE estado='excluído'").fetchone()
    print(f"Exclusão confirmada: {tid} | Total confirmado: {total}", flush=True)


QUEUE = "FROM tweets WHERE estado IN ('pronto','verificar')"


def relative_period(option, today, years=1):
    if option == "1":
        return today - timedelta(days=6), today
    if option == "2":
        previous = today.replace(day=1) - timedelta(days=1)
        year, month = previous.year, previous.month
    else:
        if not 1 <= years < today.year:
            raise ValueError("Informe um número de anos positivo e válido.")
        year, month = today.year - years, today.month
    day = min(today.day, monthrange(year, month)[1])
    return date(year, month, day), today


def describe_period(period):
    if period == (None, None):
        return "Todas as datas"
    start, end = period
    return f"{start:%d/%m/%Y} até {end:%d/%m/%Y}"


def choose_period(db):
    previous = db.execute("SELECT inicio,fim FROM ultimo_periodo").fetchone()
    today = date.today()
    entries = [(key, label, describe_period(relative_period(key, today))) for key, label in
               (("1", "Últimos 7 dias"), ("2", "Último mês"), ("3", "Último ano"))]
    entries.extend([
        ("4", "Últimos X anos", "Informe quantos anos contar a partir de hoje."),
        ("5", "Período personalizado", "Informe as datas inicial e final em DD/MM/AAAA."),
        ("6", "Todas as datas", "Inclui toda a fila, mesmo os posts sem data."),
    ])
    if previous:
        previous = tuple(date.fromisoformat(v) if v else None for v in previous)
        entries.insert(0, ("r", "Retomar o período anterior", describe_period(previous)))
    entries.append(("0", "Voltar", "Retornar à tela inicial."))
    summary = "Escolha pela data de publicação. Os dois extremos do intervalo estão incluídos."
    message = summary
    while True:
        choice = select("Exclusão / Período", entries, message)
        try:
            if choice == "0":
                return None
            if choice == "r" and previous:
                return previous
            if choice == "6":
                return None, None
            if choice in ("1", "2", "3", "4"):
                years = int(input("Quantos anos? ")) if choice == "4" else 1
                return relative_period(choice, today, years)
            if choice == "5":
                start, end = (datetime.strptime(input(f"{label} (DD/MM/AAAA): ").strip(), "%d/%m/%Y").date()
                              for label in ("Início", "Fim"))
                if start <= end:
                    return start, end
                message = "A data final precisa ser igual ou posterior à inicial."
        except ValueError:
            message = "Valor inválido. Use datas em DD/MM/AAAA ou uma quantidade positiva de anos."


def selected_posts(db, period):
    query = "SELECT id " + QUEUE
    params = ()
    if period != (None, None):
        query += " AND date(publicado_em,'unixepoch','localtime') BETWEEN ? AND ?"
        params = tuple(day.isoformat() for day in period)
    return db.execute(query + " ORDER BY (estado='verificar') DESC,length(id) DESC,id DESC", params).fetchall()


def clean(db):
    if not db.execute("SELECT 1 " + QUEUE + " LIMIT 1").fetchone():
        print("Nenhum tweet arquivado aguardando exclusão.")
        return
    account, = db.execute("SELECT nome FROM conta").fetchone()
    period = choose_period(db)
    if period is None:
        return "voltar"
    posts = selected_posts(db, period)
    header("Exclusão / Revisar seleção")
    print(f"Conta      @{account}\nPeríodo    {describe_period(period)}\nNa fila    {len(posts)}\n")
    if period != (None, None):
        unknown, = db.execute("SELECT count(*) " + QUEUE + " AND publicado_em IS NULL").fetchone()
        if unknown:
            print(f"{unknown} post(s) sem data ficaram fora do filtro. Reimporte o ZIP para recuperar as datas disponíveis.")
    if not posts:
        note("Nenhum post da fila neste período.")
        return
    note("A exclusão é permanente. Pressione Enter com o campo vazio para voltar.")
    if input(f"Para continuar, digite @{account}: ").strip() != "@" + account:
        print("Exclusão cancelada.")
        return
    with db:
        db.execute("INSERT OR REPLACE INTO ultimo_periodo VALUES (1,?,?)",
                   tuple(day.isoformat() if day else None for day in period))
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(str(ROOT / "perfil-chrome"), channel="chrome", headless=False, locale="pt-BR")
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto("https://x.com/home", wait_until="domcontentloaded")
            input("Confira o login no Chrome da ferramenta e pressione Enter. Ctrl+C interrompe. ")
            header("Exclusão / Acompanhamento")
            note(f"@{account} · {describe_period(period)} · Ctrl+C para interromper")
            for index, (tid,) in enumerate(posts, 1):
                print(f"\nPost {index} de {len(posts)}", flush=True)
                while db.execute("SELECT 1 " + QUEUE + " AND id=?", (tid,)).fetchone():
                    countdown(db)
                    process(db, page, account, tid)
        finally:
            ctx.close()
