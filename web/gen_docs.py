#!python3

'''Builds web/docs.json from the Syntax, Atoms and Quicks pages of the Jelly wiki.

Usage: python3 web/gen_docs.py [path/to/wiki/checkout]

Without an argument, the wiki is cloned into a temporary directory:
git clone https://github.com/DennisMitchell/jellylanguage.wiki.git
'''

import html
import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from names import names, syntax_names

WIKI_URL = 'https://github.com/DennisMitchell/jellylanguage.wiki.git'
HERE = os.path.dirname(os.path.abspath(__file__))

def inline(markdown):
	'''Converts the small subset of Markdown used in the tables to HTML.'''
	tokens = re.split(r'(``.+?``|`[^`]*`)', markdown)
	for index, token in enumerate(tokens):
		if token.startswith('``') and token.endswith('``'):
			tokens[index] = '<code>%s</code>' % html.escape(token[2:-2].strip())
			continue
		if token.startswith('`') and token.endswith('`') and len(token) > 1:
			tokens[index] = '<code>%s</code>' % html.escape(token[1:-1])
			continue
		token = re.sub(r'\[([^\]]*)\]\(([^)]*)\)', r'\1', token)
		token = re.sub(r'\*\*([^*]+)\*\*', r'<b>\1</b>', token)
		token = re.sub(r'(?<!\*)\*([^*]+)\*(?!\*)', r'<i>\1</i>', token)
		tokens[index] = token
	return ''.join(tokens).strip()

def cells(line):
	line = line.strip()
	if line.startswith('|'):
		line = line[1:]
	if line.endswith('|') and not line.endswith('\\|'):
		line = line[:-1]
	return [cell.replace('\\|', '|').strip() for cell in re.split(r'(?<!\\)\|', line)]

def symbol(cell):
	'''The character(s) to insert; rows like "`<newline>` or `¶`" list them last.'''
	spans = re.findall(r'``(.+?)``', cell) or re.findall(r'`([^`]+)`', cell)
	if spans:
		return spans[-1].strip()
	text = html.unescape(re.sub(r'<[^>]+>', '', cell))
	return ' ' if text == '\xa0' else text.strip()

def parse(text, default):
	'''Reads every "Symbol|Description[|Syntax]" table, one section per heading.'''
	sections = [{'name': default, 'entries': []}]
	for line in text.split('\n'):
		if line.startswith('## '):
			sections.append({'name': inline(line[3:]), 'entries': []})
		elif line.startswith('|') or line.startswith('`') or line.startswith('<code>'):
			row = cells(line)
			if len(row) < 2 or set(row[0]) <= set('-: ') or row[0].lower() == 'symbol':
				continue
			sections[-1]['entries'].append({
				'symbol': symbol(row[0]),
				'description': inline(row[1]),
				'syntax': inline(row[2]) if len(row) > 2 else ''
			})
	return [section for section in sections if section['entries']]

def read(directory, name):
	with open(os.path.join(directory, name), encoding = 'utf-8') as file:
		return file.read()

def add_names(docs):
	'''Attaches the identifiers from names.py, complaining about any mismatch.'''
	seen = {}
	unnamed = []
	used = {'syntax': set(), 'atoms': set()}
	for group, sections in docs.items():
		key = 'syntax' if group == 'syntax' else 'atoms'
		table = syntax_names if key == 'syntax' else names
		for section in sections:
			for entry in section['entries']:
				name = table.get(entry['symbol'])
				if not name:
					unnamed.append(entry['symbol'])
				elif name in seen:
					print('duplicate name %r: %s and %s' % (name, seen[name], entry['symbol']), file = sys.stderr)
				seen[name] = entry['symbol']
				used[key].add(entry['symbol'])
				entry['name'] = name or ''
	if unnamed:
		print('no name for: %s' % ' '.join(unnamed), file = sys.stderr)
	for key, table in (('syntax', syntax_names), ('atoms', names)):
		extra = set(table) - used[key]
		if extra:
			print('name for unknown symbol: %s' % ' '.join(sorted(extra)), file = sys.stderr)

def build(directory):
	docs = {
		'syntax': parse(read(directory, 'Syntax.md'), 'Syntax'),
		'atoms': parse(read(directory, 'Atoms.md'), 'Atoms'),
		'quicks': parse(read(directory, 'Quicks.md'), 'Quicks')
	}
	add_names(docs)
	return docs

if __name__ == '__main__':
	if len(sys.argv) > 1:
		docs = build(sys.argv[1])
	else:
		with tempfile.TemporaryDirectory() as directory:
			subprocess.run(['git', 'clone', '-q', '--depth', '1', WIKI_URL, directory + '/wiki'], check = True)
			docs = build(directory + '/wiki')

	path = os.path.join(HERE, 'docs.json')
	with open(path, 'w', encoding = 'utf-8') as file:
		json.dump(docs, file, ensure_ascii = False, indent = 1)
		file.write('\n')

	counts = sum(len(section['entries']) for group in docs.values() for section in group)
	print('%s: %d entries' % (path, counts))
