'''Drives the Jelly interpreter inside Pyodide.

The worker imports this once, then calls run() for every program. Each call
mimics `python3 -m jelly eu <code> [args]`: same code page handling, same
argv, same stream capture the subprocess used to give us.
'''

import io
import sys
import traceback

import jelly
from jelly import code_page, interpreter

compat = str.maketrans('\nụṿ', '¶§Ä')

# jelly.main() overwrites these nilads with the program's arguments. A fresh
# process used to forget that; a long-lived worker has to undo it by hand, or
# one run leaks its arguments into the next.
nilads = {char: interpreter.atoms[char].call for char in '³⁴⁵⁶⁷⁸⁹'}

def run(code, args, stdin):
	# The worker hands these over as JavaScript values.
	code, stdin, args = str(code), str(stdin), [str(arg) for arg in args]

	for char, call in nilads.items():
		interpreter.atoms[char].call = call

	code = ''.join(char for char in code.translate(compat) if char in code_page)
	stdout, stderr = io.StringIO(), io.StringIO()
	saved = sys.argv, sys.stdin, sys.stdout, sys.stderr

	# last_input() reads sys.argv[-1], and the ƈƓɠ atoms read sys.stdin.
	sys.argv = ['jelly', 'eu', code] + args
	sys.stdin, sys.stdout, sys.stderr = io.StringIO(stdin), stdout, stderr
	try:
		jelly.main(code, list(map(jelly.try_eval, args)), '')
	except SystemExit:
		pass
	except BaseException:
		traceback.print_exc()
	finally:
		sys.argv, sys.stdin, sys.stdout, sys.stderr = saved

	return {'stdout': stdout.getvalue(), 'stderr': stderr.getvalue()}
