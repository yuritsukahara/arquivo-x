import base64
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

from arquivo import connect
from visualizador import Viewer


class ViewerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "teste.sqlite3"
        self.db = connect(path)
        self.addCleanup(self.db.close)
        self.viewer = Viewer(path)
        self.addCleanup(self.viewer.server_close)
        self.addCleanup(self.viewer.shutdown)

    def test_browser(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            try:
                page = browser.new_page(viewport={"width": 390, "height": 800})
                page.goto(self.viewer.url)
                page.evaluate("document.fonts.ready")
                self.assertTrue(page.evaluate("Array.from(document.fonts).some(f => f.family === 'Inter' && f.status === 'loaded')"))
                self.assertTrue(page.get_by_text("Arquivo vazio").is_visible())
                content = "ÁRVORE <script>alert(1)</script>"
                with self.db:
                    self.db.executemany("INSERT INTO tweets (id,texto,curtidas) VALUES (?,?,?)",
                                        [(str(i), content if i == 25 else f"Exemplo {i}", 0) for i in range(26)])
                    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jCy8AAAAASUVORK5CYII=")
                    self.db.execute("INSERT INTO midias VALUES (?,?,?)", ("25", "exemplo.png", png))
                page.reload()
                self.assertEqual(page.locator("article").count(), 20)
                page.get_by_role("link", name="Próxima").click()
                self.assertEqual(page.locator("article").count(), 6)
                page.get_by_label("Buscar no texto").fill("árvore")
                page.get_by_label("Estado", exact=True).select_option("pronto")
                page.get_by_role("button", name="Buscar").click()
                self.assertEqual(page.locator("article").count(), 1)
                self.assertTrue(page.get_by_text(content, exact=True).is_visible())
                self.assertTrue(page.get_by_text("0 curtidas").is_visible())
                self.assertEqual(page.locator("img").evaluate("img => img.decode().then(() => img.naturalWidth)"), 1)
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            finally:
                browser.close()

    def test_media_range_and_access(self):
        with self.db:
            self.db.execute("INSERT INTO tweets (id,texto) VALUES ('1','teste')")
            self.db.execute("INSERT INTO midias VALUES ('1','teste.mp4',?)", (b"0123456789",))
        url = self.viewer.url + "midia/1"
        with urlopen(Request(url, headers={"Range": "bytes=3-5"})) as res:
            self.assertEqual((res.status, res.read()), (206, b"345"))
        with self.assertRaises(HTTPError) as error:
            urlopen(Request(url, headers={"Host": "outro.local"}))
        self.assertEqual(error.exception.code, 404)
