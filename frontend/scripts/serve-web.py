"""Local Expo SPA server. Route navigation/reload to index.html, never missing assets."""
import argparse
import functools
import http.server
import pathlib
from urllib.parse import urlsplit


class SPAHandler(http.server.SimpleHTTPRequestHandler):
    def send_head(self):
        path = pathlib.Path(self.translate_path(self.path))
        request_path = urlsplit(self.path).path
        if not path.exists() and not pathlib.PurePosixPath(request_path).suffix and not request_path.startswith(("/_expo/", "/assets/")):
            self.path = "/index.html"
        return super().send_head()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", default="dist")
    parser.add_argument("--port", type=int, default=8081)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    directory = pathlib.Path(args.directory).resolve()
    if not (directory / "index.html").is_file():
        parser.error("Build the web app first (yarn build:web).")
    handler = functools.partial(SPAHandler, directory=str(directory))
    http.server.ThreadingHTTPServer((args.host, args.port), handler).serve_forever()
