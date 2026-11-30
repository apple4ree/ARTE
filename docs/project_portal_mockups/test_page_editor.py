"""Focused API and browser checks on a temporary copy, never the public page."""
import functools
import base64
import json
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

SITE = Path(__file__).parent / 'hybrid_site'
sys.path.insert(0, str(SITE))
import page_editor as editor


class PageEditorTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'a' / 'b' / 'site'
        self.root.mkdir(parents=True)
        for name in [editor.PAGE, 'paper-plan-editor.js', 'paper-plan-editor.css']:
            shutil.copyfile(SITE / name, self.root / name)
        (self.root / 'assets').symlink_to((SITE / 'assets').resolve(), target_is_directory=True)
        root = self.root

        class Handler(SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send_json(self, status, data):
                payload = json.dumps(data).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_GET(self):
                if not editor.handle(self, root, 'test-only-secret', 'GET'):
                    super().do_GET()

            def do_POST(self):
                editor.handle(self, root, 'test-only-secret', 'POST')

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Handler, directory=str(root)))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def call(self, body=None, token='test-only-secret', origin=None):
        headers = {'X-Portal-Token': token, 'Content-Type': 'application/json'}
        if origin:
            headers['Origin'] = origin
        request = Request(self.url + editor.API,
                          data=json.dumps(body).encode() if body is not None else None,
                          headers=headers)
        try:
            response = urlopen(request)
        except HTTPError as error:
            response = error
        return response.status, json.load(response)

    def test_auth_conflict_sanitization_backup(self):
        _, before = self.call()
        payload = {'revision': before['revision'], 'html': '<section><h2>수정</h2><p onclick="alert(1)">본문</p><img src="x" onerror="alert(1)"><a href="javascript:alert(1)">링크</a><script>alert(1)</script></section>'}
        self.assertEqual(self.call(payload, token='')[0], 401)
        self.assertEqual(self.call(payload, origin='https://other.example')[0], 403)
        self.assertEqual(self.call({'revision': 'stale', 'html': '<p>bad</p>'})[0], 409)
        self.assertEqual(self.call(payload)[0], 200)
        _, after = self.call()
        self.assertNotEqual(before['revision'], after['revision'])
        for unsafe in ['onclick', 'onerror', 'javascript:', '<script>']:
            self.assertNotIn(unsafe, after['html'])
        self.assertEqual(self.call(payload)[0], 409)
        backup = Path(self.temp.name) / '.portal_page_history' / (before['revision'] + '.html')
        self.assertIn(before['html'], backup.read_text())
        self.assertEqual(self.call({'revision': after['revision'], 'html': ''})[0], 400)

    def test_image_allowlist(self):
        self.assertIn('data:image/png', editor.sanitize('<img src="data:image/png;base64,aGVsbG8=">'))
        for source in ['data:text/html;base64,aGVsbG8=', 'data:image/svg+xml;base64,aGVsbG8=', 'javascript:alert(1)']:
            self.assertNotIn('src=', editor.sanitize(f'<img src="{source}">'))
        self.assertNotIn('href=', editor.sanitize('<a href="data:text/html,hi">link</a>'))

    def test_browser(self):
        try:
            from selenium import webdriver
            from selenium.webdriver.common.by import By
            from selenium.webdriver.common.keys import Keys
            from selenium.webdriver.support.ui import WebDriverWait
        except ImportError:
            self.skipTest('Install selenium to run browser interactions')
        options = webdriver.ChromeOptions()
        for argument in ['--headless=new', '--no-sandbox', '--disable-dev-shm-usage', '--window-size=1440,1100']:
            options.add_argument(argument)
        driver = webdriver.Chrome(options=options)
        wait = WebDriverWait(driver, 20)
        try:
            driver.get(self.url + '/' + editor.PAGE)
            self.assertNotEqual(driver.find_element(By.TAG_NAME, 'main').get_attribute('contenteditable'), 'true')
            driver.execute_script("sessionStorage.setItem('arte-page-author', 'test-only-secret')")
            driver.refresh()
            wait.until(lambda d: d.find_element(By.TAG_NAME, 'main').get_attribute('contenteditable') == 'true')
            paragraph = driver.find_element(By.CSS_SELECTOR, '#abstract > p')
            paragraph.click()
            paragraph.send_keys(Keys.HOME, '자동저장 시험 ')
            wait.until(lambda d: d.find_element(By.CSS_SELECTOR, '[role=status]').text == '저장됨')
            self.assertIn('자동저장 시험', self.call()[1]['html'])
            driver.find_element(By.CSS_SELECTOR, '[data-action=undo]').click()
            wait.until(lambda d: d.find_element(By.CSS_SELECTOR, '[role=status]').text == '저장됨')
            driver.find_element(By.CSS_SELECTOR, '[data-action=redo]').click()
            wait.until(lambda d: d.find_element(By.CSS_SELECTOR, '[role=status]').text == '저장됨')
            image = driver.find_element(By.CSS_SELECTOR, '#figure-1 img')
            driver.execute_script('arguments[0].click()', image)
            driver.find_element(By.CSS_SELECTOR, '[data-size=small]').click()
            wait.until(lambda d: d.find_element(By.CSS_SELECTOR, '[role=status]').text == '저장됨')
            self.assertIn('data-size="small"', self.call()[1]['html'])
            driver.execute_script("const p=document.createElement('p'); p.id='slash-test'; p.innerHTML='<br>'; document.querySelector('main').append(p); p.scrollIntoView({block:'center',behavior:'instant'}); document.querySelector('main').focus(); const r=document.createRange(); r.selectNodeContents(p); r.collapse(true); const s=getSelection(); s.removeAllRanges(); s.addRange(r);")
            driver.switch_to.active_element.send_keys('/')
            wait.until(lambda d: d.find_element(By.CSS_SELECTOR, '[data-kind=h3]').is_displayed())
            driver.find_element(By.CSS_SELECTOR, '[data-kind=h3]').click()
            driver.switch_to.active_element.send_keys('새 소제목')
            wait.until(lambda d: d.find_element(By.CSS_SELECTOR, '[role=status]').text == '저장됨')
            self.assertIn('<h3>새 소제목</h3>', self.call()[1]['html'])
            # Exercise image replacement without touching manuscript assets.
            upload = Path(self.temp.name) / 'pixel.png'
            upload.write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aH9sAAAAASUVORK5CYII='))
            driver.execute_script("document.querySelector('#figure-1 img').click()")
            driver.find_element(By.CSS_SELECTOR, 'input[type=file]').send_keys(str(upload))
            wait.until(lambda d: d.find_element(By.CSS_SELECTOR, '[role=status]').text == '저장됨')
            wait.until(lambda d: d.find_element(By.CSS_SELECTOR, '#figure-1 img').get_attribute('src').startswith('data:image/png'))
            self.assertIn('data:image/png', self.call()[1]['html'])
            # Use the same drag/drop events consumed by the block handle.
            driver.execute_script("const p=document.querySelector('#abstract > p'); p.dispatchEvent(new MouseEvent('mousemove',{bubbles:true})); const dt=new DataTransfer(); document.querySelector('.page-editor-grip').dispatchEvent(new DragEvent('dragstart',{bubbles:true,dataTransfer:dt})); const target=document.querySelector('#abstract > blockquote'); const r=target.getBoundingClientRect(); target.dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer:dt,clientY:r.bottom-1}));")
            wait.until(lambda d: d.find_element(By.CSS_SELECTOR, '[role=status]').text == '저장됨')
            self.assertEqual(driver.execute_script("return document.querySelector('#abstract > p').previousElementSibling.tagName"), 'BLOCKQUOTE')
            driver.refresh()
            wait.until(lambda d: d.find_element(By.TAG_NAME, 'main').get_attribute('contenteditable') == 'true')
            self.assertIn('새 소제목', driver.find_element(By.TAG_NAME, 'main').text)
            driver.set_window_size(390, 844)
            self.assertLessEqual(driver.execute_script('return document.documentElement.scrollWidth'), 390)
            driver.save_screenshot('/tmp/arte-inline-editor-mobile.png')
            driver.set_window_size(1440, 1100)
            driver.execute_script("document.querySelector('#figures').scrollIntoView()")
            driver.save_screenshot('/tmp/arte-inline-editor-desktop.png')
        finally:
            driver.quit()


if __name__ == '__main__':
    unittest.main()
