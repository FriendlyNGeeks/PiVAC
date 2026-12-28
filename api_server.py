from http.server import BaseHTTPRequestHandler, HTTPServer
import os


class MyServer(BaseHTTPRequestHandler):
    def do_GET(self):
        body = os.environ.get("jsonData", '{"data":[]}').encode("utf-8")
        self.send_response(200)
        self.send_header("Content-type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class apiHttp:
    def __init__(self):
        self.webServer = HTTPServer(("0.0.0.0", 80), MyServer)

    def start(self):
        self.webServer.serve_forever()
