#!python3

'''A tiny local web interface for writing and running Jelly code.

Jelly itself runs in the browser under Pyodide, so this only serves files:
everything in web/, plus the jelly package the worker loads into wasm. Any
static server exposing both directories will do.

Usage: python3 web/server.py [port]
'''

import http.server
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

class Handler(http.server.SimpleHTTPRequestHandler):
	def __init__(self, *args, **kwargs):
		super().__init__(*args, directory = HERE, **kwargs)

	def log_message(self, *args):
		pass

	def translate_path(self, path):
		# The worker loads the interpreter from /jelly/, which lives beside
		# web/ rather than inside it. Rebase those onto the repository root,
		# after the base class has sanitised the path.
		local = super().translate_path(path)
		if path.split('?')[0].split('#')[0].startswith('/jelly/'):
			return os.path.join(ROOT, os.path.relpath(local, HERE))
		return local

if __name__ == '__main__':
	port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
	server = http.server.ThreadingHTTPServer(('127.0.0.1', port), Handler)
	print('http://127.0.0.1:%d/' % port)
	try:
		server.serve_forever()
	except KeyboardInterrupt:
		pass
