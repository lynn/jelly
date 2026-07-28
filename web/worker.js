import {loadPyodide} from 'https://cdn.jsdelivr.net/pyodide/v314.0.3/full/pyodide.mjs';

const MODULES = ['__init__.py', 'utils.py', 'interpreter.py', 'dictionary.py'];

let runner = null;

function status(text) {
	postMessage({type: 'status', text});
}

async function boot() {
	status('Loading Python…');
	const pyodide = await loadPyodide({
		indexURL: 'https://cdn.jsdelivr.net/pyodide/v314.0.3/full/'
	});

	// sympy backs a good number of atoms and is pulled in through a lazy
	// import, which Pyodide cannot satisfy mid-run — it has to be on disk
	// before any program starts.
	status('Loading sympy…');
	await pyodide.loadPackage('sympy');

	status('Loading Jelly…');
	const sources = await Promise.all(
		[...MODULES.map(name => 'jelly/' + name), 'runner.py']
			.map(path => fetch(path).then(response => {
				if (!response.ok) throw new Error(path + ': ' + response.status);
				return response.text();
			}))
	);
	const driver = sources.pop();

	pyodide.FS.mkdir('/lib/jelly');
	MODULES.forEach((name, index) => {
		pyodide.FS.writeFile('/lib/jelly/' + name, sources[index]);
	});
	pyodide.runPython('import sys; sys.path.insert(0, "/lib")');
	runner = pyodide.runPython(driver + '\nrun');

	postMessage({type: 'ready'});
}

const booted = boot().catch(error => {
	postMessage({type: 'failed', text: String(error)});
	throw error;
});

onmessage = async event => {
	const {id, code, args, stdin} = event.data;
	await booted;
	let result;
	try {
		const value = runner(code, args, stdin);
		result = {stdout: value.get('stdout'), stderr: value.get('stderr')};
		value.destroy();
	} catch (error) {
		result = {stdout: '', stderr: String(error)};
	}
	postMessage({type: 'result', id, ...result});
};
