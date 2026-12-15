from threading import Thread
from urllib.request import ProxyHandler, build_opener
from wsgiref.simple_server import make_server

import pytest

from config.wsgi import application


@pytest.mark.django_db(transaction=True)
def test_loopback():
    with make_server("127.0.0.1", 0, application) as server:
        server.timeout = 5
        worker = Thread(target=server.handle_request)
        worker.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/health/"
            with build_opener(ProxyHandler({})).open(url, timeout=5) as response:
                assert response.status == 200
                assert response.read() == b'{"status": "ok"}'
        finally:
            worker.join(timeout=6)
