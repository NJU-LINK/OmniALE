"""Static HTTP range-request handler for local browser evaluation."""
from http.server import SimpleHTTPRequestHandler
import os
import re


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_head(self):
        self.byte_count = None
        path = self.translate_path(self.path)
        header = self.headers.get("Range", "")
        if os.path.isfile(path) and header:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", header)
            if m:
                size = os.path.getsize(path)
                start = int(m[1]) if m[1] else max(0, size - int(m[2]))
                end = min(size - 1, int(m[2])) if m[1] and m[2] else size - 1
                if start >= size or end < start:
                    self.send_error(416)
                    return None
                self.send_response(206)
                self.send_header("Content-Type", self.guess_type(path))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Content-Length", str(end - start + 1))
                self.end_headers()
                f = open(path, "rb")
                f.seek(start)
                self.byte_count = end - start + 1
                return f
        return super().send_head()

    def copyfile(self, source, outputfile):
        try:
            if self.byte_count is None:
                return super().copyfile(source, outputfile)
            left = self.byte_count
            while left:
                data = source.read(min(left, 1024 * 1024))
                if not data:
                    break
                outputfile.write(data)
                left -= len(data)
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass
