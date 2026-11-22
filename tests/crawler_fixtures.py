"""Test doubles for the Python crawlers. The C++ driver owns the assertions."""

from types import SimpleNamespace

import requests


class Response:
    def __init__(self, status, text="", headers=None, payload=None):
        self.status_code = status
        self.text = text
        self.content = text.encode()
        self.headers = headers if headers is not None else {"Content-Type": "text/html"}
        self.payload = payload

    def json(self):
        return self.payload


class ApiSession:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def get(self, url, params, timeout):
        self.calls.append(params)
        return next(self.responses)


class WikiSession:
    def __init__(self, pages):
        self.pages = pages
        self.hits = {}
        self.on_get = None

    def get(self, url, headers=None, timeout=None):
        if url.endswith("/robots.txt"):
            return Response(404)
        self.hits[url] = self.hits.get(url, 0) + 1
        if self.on_get is not None:
            self.on_get()
        status_or_page = self.pages[url]
        if isinstance(status_or_page, requests.RequestException):
            raise status_or_page
        if isinstance(status_or_page, int):
            return Response(status_or_page)
        return Response(200, status_or_page)


def page(canonical, title, body, links=()):
    anchors = "".join(f'<a href="{link}">ссылка</a>' for link in links)
    return (f'<html><head><title>{title}</title><link rel="canonical" href="{canonical}">'
            f'</head><body><div id="mw-content-text"><p>{body}</p>{anchors}</div></body></html>')


fixtures = SimpleNamespace(Response=Response, ApiSession=ApiSession, WikiSession=WikiSession, page=page)
