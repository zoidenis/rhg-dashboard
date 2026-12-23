"""/i18n.js travels compressed to a browser that takes gzip, plain to one that does not, and not at all when it holds it."""
import gzip
import http.client
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server


class I18n(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def get(self, **headers):
        c = http.client.HTTPConnection(*self.srv.server_address, timeout=10)
        c.request("GET", "/i18n.js", headers={k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        body = r.read()
        c.close()
        return r, body

    def test_the_three_answers(self):
        plain_r, plain = self.get()
        self.assertEqual(plain_r.status, 200)
        self.assertIsNone(plain_r.getheader("Content-Encoding"))
        self.assertTrue(plain.startswith(b"window.PULSE_SQ="))
        zip_r, packed = self.get(Accept_Encoding="gzip, br")
        self.assertEqual(zip_r.getheader("Content-Encoding"), "gzip")
        self.assertEqual(gzip.decompress(packed), plain)
        self.assertLess(len(packed), len(plain) / 2)
        tag = zip_r.getheader("ETag")
        self.assertEqual(tag, plain_r.getheader("ETag"))
        for t in (tag, "W/" + tag):
            r, body = self.get(If_None_Match=t, Accept_Encoding="gzip")
            self.assertEqual((r.status, body), (304, b""))


if __name__ == "__main__":
    unittest.main()
