import io
import json
import unittest
import zipfile
from contextlib import redirect_stdout
from datetime import date, datetime
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from arquivo import connect, import_zip, publication_time
from limpeza import choose_period, clean, countdown, pause, prepare, process, relative_period, retry_delay, selected_posts, server_delay


def sample_zip(account="exemplo"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("data/account.js", json.dumps([{"account": {"username": account}}]))
        items = [
            {"id": "11", "full_text": "Texto de teste", "favorite_count": "0", "created_at": "Tue Dec 08 12:00:00 +0000 2026",
             "extended_entities": {"media": [{"type": "photo"}]}},
            {"id": "12", "full_text": "RT @exemplo: repost"},
            {"id": "13", "full_text": "Vídeo", "extended_entities": {"media": [{"type": "video"}]}},
        ]
        z.writestr("data/tweets.js", "window.YTD.tweets.part0 = " + json.dumps([{"tweet": t} for t in items]))
        z.writestr("data/tweets_media/11-imagem.jpg", b"sample")
    buf.seek(0)
    return buf


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)
        prepare(self.db)
        import_zip(self.db, sample_zip())

    def test_import(self):
        import_zip(self.db, sample_zip())
        self.assertEqual(self.db.execute("SELECT id,estado,curtidas FROM tweets ORDER BY id").fetchall(),
                         [("11", "pronto", 0), ("13", "falta mídia", None)])
        self.assertEqual(self.db.execute("SELECT arquivo FROM midias").fetchall(), [(b"sample",)])
        with self.assertRaises(ValueError):
            import_zip(self.db, sample_zip("outra"))

    def test_wait_headers(self):
        self.assertEqual(server_delay({"retry-after": "123", "x-rate-limit-reset": "400"}, 100), 300)
        self.assertEqual(server_delay({"retry-after": "Thu, 01 Jan 1970 00:03:20 GMT"}, 100), 100)

    def test_backoff_windows(self):
        for failures, low, high in [(0,60,60), (1,144,180), (2,432,540), (100,69120,86400)]:
            with patch("limpeza.random.randint", return_value=high) as draw:
                self.assertEqual(retry_delay(failures), high)
                draw.assert_called_once_with(low, high)

    def test_skip_local_wait(self):
        with redirect_stdout(io.StringIO()), patch("limpeza.time.time", return_value=100):
            pause(self.db, "Post ainda visível", {})
            with patch("sys.stdin.isatty", return_value=True), patch("limpeza.os.name", "nt"), patch("limpeza.retry_key", return_value=True), patch("limpeza.time.sleep") as sleep:
                countdown(self.db)
                sleep.assert_not_called()
        self.assertEqual(self.db.execute("SELECT falhas,retomar FROM ritmo").fetchone(), (1,0))

    def test_short_server_wait_survives_manual_key(self):
        with redirect_stdout(io.StringIO()):
            with patch("limpeza.time.time", return_value=100):
                pause(self.db, "Limite informado pelo X", {"retry-after":"2"})
            self.assertEqual(self.db.execute("SELECT retomar,prazo_x FROM ritmo").fetchone(), (102,102))
            with patch("sys.stdin.isatty", return_value=True), patch("limpeza.os.name", "nt"), patch("limpeza.retry_key", return_value=True), patch("limpeza.time.time", side_effect=[100,100,102]), patch("limpeza.time.sleep") as sleep:
                countdown(self.db)
                sleep.assert_called_once_with(1)

    def test_relative_calendar(self):
        today = date(2024, 3, 31)
        self.assertEqual(relative_period("1", today), (date(2024, 3, 25), today))
        self.assertEqual(relative_period("2", today)[0], date(2024, 2, 29))
        self.assertEqual(relative_period("3", date(2024, 2, 29))[0], date(2023, 2, 28))
        self.assertEqual(relative_period("4", today, 5)[0], date(2019, 3, 31))
        with self.assertRaises(ValueError):
            relative_period("4", today, 0)

    def test_period_queue(self):
        stamp, = self.db.execute("SELECT publicado_em FROM tweets WHERE id='11'").fetchone()
        self.assertEqual(stamp, publication_time("2026-12-08T12:00:00Z"))
        day = datetime.fromtimestamp(stamp).date()
        self.db.execute("INSERT INTO tweets(id,texto) VALUES ('20','sem data')")
        self.db.execute("INSERT INTO tweets(id,texto,estado,publicado_em) VALUES ('21','anterior','verificar',?)", (stamp-86400,))
        self.db.execute("INSERT INTO tweets(id,texto,publicado_em) VALUES ('22','posterior',?)", (stamp+86400,))
        self.assertEqual(selected_posts(self.db, (day, day)), [('11',)])
        self.assertEqual(len(selected_posts(self.db, (None, None))), 4)
        self.db.execute("UPDATE tweets SET publicado_em=NULL,estado='excluído' WHERE id='11'")
        import_zip(self.db, sample_zip())
        self.assertEqual(self.db.execute("SELECT estado,publicado_em FROM tweets WHERE id='11'").fetchone(), ('excluído', stamp))

    def test_resume_absolute_period_and_cancel(self):
        self.db.execute("INSERT INTO ultimo_periodo VALUES (1,'2024-03-01','2024-03-31')")
        with patch('builtins.input', return_value='R'), redirect_stdout(io.StringIO()):
            self.assertEqual(choose_period(self.db), (date(2024,3,1), date(2024,3,31)))
        with patch('builtins.input', side_effect=['5','20/03/2024','19/03/2024','0']), patch('limpeza.sync_playwright') as browser, redirect_stdout(io.StringIO()):
            clean(self.db)
            browser.assert_not_called()

    def exercise_browser(self, scenario):
        deleted = False
        tried = 0
        def route(r):
            nonlocal deleted, tried
            if r.request.url.endswith("/DeleteTweet"):
                tried += 1
                deleted = scenario == "ok"
                r.fulfill(status=429 if scenario == "limite" else 200,
                          headers={"Retry-After": "1000"}, json={"data": {"delete_tweet": {}}})
                return
            if r.request.url != "https://x.com/exemplo/status/11":
                r.abort()
                return
            nav = '<nav><a href="/exemplo">Perfil</a></nav>'
            html = nav + ('<p>Este post foi excluído.</p>' if deleted else """
                <article aria-label="publicação">
                  <a href="/exemplo/status/11"><time>Hoje</time></a>
                  <div role="group" aria-label="3 respostas, 12 curtidas, 1.234 visualizações"></div>
                  <button onclick="menu.hidden=false">Mais</button>
                </article>
                <button id="menu" hidden role="menuitem" onclick="dialogo.hidden=false">Excluir</button>
                <div role="alertdialog" hidden id="dialogo"><button onclick="apagar()">Excluir</button></div>
                <script>function apagar(){fetch('/teste/DeleteTweet',{method:'POST',
                headers:{'Content-Type':'application/json'},body:JSON.stringify({variables:{tweet_id:'11'}})})}</script>
            """)
            r.fulfill(content_type="text/html; charset=utf-8", body=html)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            try:
                page = browser.new_page(service_workers="block")
                page.route("**/*", route)
                with redirect_stdout(io.StringIO()):
                    process(self.db, page, "exemplo", "11")
            finally:
                browser.close()
        self.assertEqual(tried, 1)
        return self.db.execute("SELECT estado,curtidas,visualizacoes FROM tweets WHERE id='11'").fetchone()

    def test_confirmed(self):
        self.assertEqual(self.exercise_browser("ok"), ("excluído", 12, 1234))

    def test_silent_failure(self):
        self.assertEqual(self.exercise_browser("silencioso")[0], "verificar")
        self.assertEqual(self.db.execute("SELECT motivo FROM pausas").fetchone()[0], "Post ainda visível")

    def test_explicit_limit(self):
        self.assertEqual(self.exercise_browser("limite")[0], "verificar")
        self.assertEqual(self.db.execute("SELECT segundos FROM pausas").fetchone()[0], 1000)


if __name__ == "__main__":
    unittest.main()
