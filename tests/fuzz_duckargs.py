"""
Fuzzer for duckargs. Looks for command line arguments that make duckargs crash, or make it
generate Python or C code that is not valid.

    pip install -r dev_requirements.txt

    python tests/fuzz_duckargs.py                       # fuzz python & C for 30 seconds
    python tests/fuzz_duckargs.py --seconds 600         # fuzz for longer
    python tests/fuzz_duckargs.py --lang c --seed 5     # C only, different random cases
    python tests/fuzz_duckargs.py --lang c --check -- -a --apple 5    # check one set of arguments

There are two stages:

1. Names: every python keyword / builtin, and every identifier in the C headers used by generated
   code, is tried as an option name and as a positional argument. This list is finite, so it is
   tested exhaustively. It always runs to completion, and does not count towards --seconds.
2. Random: Hypothesis builds random arguments, and shrinks the ones that fail.

An argument list passes if duckargs rejects it with ValueError or RuntimeError (which the CLI reports
as a normal error), or if the generated code is valid:

* Python code must compile without warnings, and must run, both with no arguments and with --help
* C code must pass 'gcc -Wall'. Findings are marked ERROR if gcc rejects the code, or WARNING if
  it only gives a warning

Exits with status 1 if there were any findings, and 0 if not. This file is deliberately not named
'test_*.py', so that it is not run with the unit tests.
"""
import argparse
import builtins
import contextlib
import io
import keyword
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import warnings
from concurrent.futures import ProcessPoolExecutor
from unittest import mock

from hypothesis import HealthCheck, Phase, given, seed, settings, strategies as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import duckargs
from duckargs import generate_c_code, generate_python_code, process_args

GCC_TIMEOUT_SECS = 30

# Random cases per Hypothesis run. Each worker keeps starting new runs until its time is up
EXAMPLES_PER_RUN = 2000

# All headers that generated C code can include
C_HEADERS = ['stdlib.h', 'stdio.h', 'stdbool.h', 'getopt.h', 'string.h']

C_KEYWORDS = """
    auto break case char const continue default do double else enum extern float for goto if inline
    int long register restrict return short signed sizeof static struct switch typedef union unsigned
    void volatile while _Alignas _Alignof _Atomic _Bool _Complex _Generic _Imaginary _Noreturn
    _Static_assert _Thread_local alignas alignof bool constexpr false nullptr static_assert
    thread_local true typeof typeof_unqual asm
""".split()

# Names used inside the generated programs
PYTHON_TEMPLATE_NAMES = ['argparse', 'parser', 'args', 'main', 'self', 'help', 'dest', 'choices']
C_TEMPLATE_NAMES = ['main', 'argc', 'argv', 'ret', 'ch', 'i', 'endptr', 'choice_idx', 'parse_args',
                    'print_usage', 'long_options', 'option', 'a_choices', 'opt_3d', 'help']


# --- Checks: each returns None if the arguments are OK, or a string describing the problem.
# --- Problems with the same description are treated as the same bug.

def _generate(generator, args):
    """
    Return (code, problem). Both are None if duckargs rejected the arguments
    """
    try:
        code = generator(['duckargs'] + args)
    except (ValueError, RuntimeError):
        return None, None
    except Exception as e:
        return None, f"CRASH: duckargs raised {type(e).__name__}"

    try:
        code.encode('utf-8')
    except UnicodeEncodeError:
        return None, "CRASH: generated code cannot be encoded as UTF-8, so it cannot be printed"

    return code, None

def _run_python(compiled, prog_args):
    """
    Run a generated python program in this process (much faster than starting an interpreter)

    :return: tuple of (exit status, exception)
    """
    out = io.StringIO()
    with mock.patch.object(sys, 'argv', ['prog'] + prog_args), warnings.catch_warnings(), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        warnings.simplefilter('ignore')
        try:
            exec(compiled, {'__name__': '__main__'})
        except SystemExit as e:
            return e.code or 0, None
        except Exception as e:
            return None, e

    return 0, None

def check_python(args):
    code, problem = _generate(generate_python_code, args)
    if code is None:
        return problem

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        try:
            compiled = compile(code, 'generated.py', 'exec')
        except (SyntaxError, ValueError) as e:
            # Include the kind of line that failed, to tell apart bugs with the same message
            text = (getattr(e, 'text', None) or '').strip()
            where = re.match(r'[\w.]*', text)[0]
            return f"ERROR: {type(e).__name__}: {_normalize(getattr(e, 'msg', None) or str(e))} (at '{where}')"

    if caught:
        return f"WARNING: {caught[0].category.__name__}: {_normalize(str(caught[0].message))}"

    opts = process_args(duckargs._is_python_reserved_str, ['duckargs'] + args)

    # Running with no arguments is only a usage error if there are positional arguments
    has_positionals = any(o.is_positional() for o in opts)
    runs = [([], (0, 2) if has_positionals else (0,))]
    if '--help' not in [o.longopt for o in opts]:
        runs.append((['--help'], (0,)))

    for prog_args, allowed in runs:
        desc = f"when run with {' '.join(prog_args) or 'no arguments'}"
        status, exc = _run_python(compiled, prog_args)
        if exc is not None:
            return f"ERROR: {type(exc).__name__} {desc}: {_normalize(str(exc))}"
        if status not in allowed:
            return f"ERROR: exit status {status} {desc}"

    return None

def check_c(args):
    code, problem = _generate(generate_c_code, args)
    if code is None:
        return problem

    result = subprocess.run(['gcc', '-Wall', '-fsyntax-only', '-x', 'c', '-'], input=code.encode('utf-8'),
                            capture_output=True, timeout=GCC_TIMEOUT_SECS, env={**os.environ, 'LC_ALL': 'C'})
    stderr = result.stderr.decode('utf-8', errors='replace')

    if result.returncode != 0:
        match = re.search(r'error: (.*)', stderr)
        return f"ERROR: gcc: {_normalize(match[1] if match else stderr[:200])}"

    match = re.search(r'warning: (.*)', stderr)
    return f"WARNING: gcc: {_normalize(match[1])}" if match else None

def _normalize(msg):
    """
    Remove details that depend on the exact arguments from an error message
    """
    msg = msg.split('\n')[0]
    # Quoted names are replaced, but quoted punctuation (e.g. '=') is kept
    msg = re.sub(r"'([^']*)'|\"([^\"]*)\"", lambda m: 'X' if re.search(r'\w', m[0]) else m[0], msg)
    return re.sub(r'\d+', 'N', msg)[:120]

CHECKS = {'python': check_python, 'c': check_c}


# --- Random arguments

def _args_strategy(lang):
    names = sorted(set(keyword.kwlist + PYTHON_TEMPLATE_NAMES if lang == 'python'
                       else C_KEYWORDS + C_TEMPLATE_NAMES + ['NULL', 'EOF', 'printf']))

    # Characters that mean something to python, C, printf, argparse, getopt or duckargs itself.
    # '\udcff' is how python represents a byte in sys.argv that is not valid UTF-8. NUL is left
    # out because the OS does not allow it in arguments.
    special = st.sampled_from(list("a019-_=?:+'\"\\%{}(),.;/*# \n\r\t\x0b\x0c\x1b") + ['\u2028', '\u0663', '\udcff'])
    ordinary = st.characters(exclude_characters='\0', exclude_categories=['Cs'])
    # Not st.text(), which merges these into a single set of characters, so that the special ones
    # are almost never chosen
    text = st.lists(st.one_of(special, special, ordinary), max_size=6).map(''.join)

    name = st.one_of(st.sampled_from(names), st.from_regex(r'[a-z][a-z0-9_-]{0,5}', fullmatch=True), text)

    numbers = st.one_of(
        st.integers().map(str),
        st.integers().map(hex),
        st.floats(allow_nan=False, allow_infinity=False).map(repr),
        st.sampled_from(['0', '-0', '+5', '0x', '012', '.5', '5.', '1e5', '1e999', '1e-999', 'nan', 'inf',
                         str(2 ** 63), str(-2 ** 63), str(2 ** 64)]))

    choices = st.lists(st.one_of(name, numbers), min_size=2, max_size=4).map(','.join)

    # __file__ is here because duckargs treats the name of any existing file as a file argument
    value = st.one_of(name, numbers, choices, text, st.sampled_from(['', 'FILE', '??/', '%s', __file__]))

    # Mostly sensible short options, so that most cases get past the duckargs error checks
    short_char = st.one_of(st.sampled_from('abcdefghijklmnopqrstuvwxyzABCWXYZ0159'),
                           st.sampled_from('abcdefghijklmnopqrstuvwxyzABCWXYZ0159'),
                           st.one_of(special, ordinary))
    short = st.one_of(short_char, short_char, short_char, st.sampled_from(['', 'h'])).map(lambda c: '-' + c)
    longopt = name.map(lambda n: '--' + n)

    one_arg = st.one_of(
        st.tuples(value),
        st.tuples(short),
        st.tuples(short, value),
        st.tuples(short, longopt),
        st.tuples(short, longopt, value),
        # Generated C code declares '<name>_choices' for an option with choices, so make it likely
        # that both of these are used together
        st.tuples(st.just('-a'), choices),
        st.tuples(short, st.just('--a_choices')))

    return st.lists(one_arg, min_size=1, max_size=5).map(lambda groups: [a for g in groups for a in g])


class FuzzFailure(Exception):
    pass

class OutOfTime(KeyboardInterrupt):
    """
    Stops Hypothesis immediately, even while shrinking. Must be a KeyboardInterrupt, since Hypothesis
    treats other exceptions as test failures
    """

def _size(args):
    return (len(args), sum(len(a) for a in args), args)

def fuzz_worker(lang, base_seed, seconds, tmpdir):
    """
    Generate random arguments until the time is up

    :return: tuple of (number of cases, {problem: smallest arguments})
    """
    # duckargs checks whether values are existing files, so run in an empty directory
    os.chdir(tmpdir)
    check = CHECKS[lang]
    deadline = time.monotonic() + seconds
    found = {}
    counts = {'cases': 0}

    # Hypothesis treats failures with different exception types as different bugs, and shrinks
    # each one separately, so use a new type for each problem
    exc_types = {}

    def run(run_seed, known):
        @seed(run_seed)
        @settings(max_examples=EXAMPLES_PER_RUN, deadline=None, database=None, print_blob=False,
                  phases=[Phase.generate, Phase.shrink], suppress_health_check=list(HealthCheck))
        @given(_args_strategy(lang))
        def test(args):
            if time.monotonic() > deadline:
                raise OutOfTime()

            counts['cases'] += 1
            problem = check(args)
            if problem is None:
                return

            if problem not in found or _size(args) < _size(found[problem]):
                found[problem] = args

            # Problems from earlier runs have already been shrunk. Ignoring them lets Hypothesis
            # look for bugs that would otherwise be hidden behind them
            if problem not in known:
                exc_type = exc_types.setdefault(problem, type('FuzzFailure', (FuzzFailure,), {}))
                raise exc_type(problem)

        # Hypothesis prints a report for each failure, but we print our own at the end
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            test()

    run_num = 0
    while True:
        known = set(found)
        try:
            run(base_seed * 1000003 + run_num, known)
        except OutOfTime:
            return counts['cases'], found
        except Exception:
            # One or more FuzzFailures, already saved in 'found'. Anything else is a bug in the fuzzer
            if set(found) == known:
                raise

        run_num += 1


# --- Exhaustive check of names

def _all_names(lang):
    if lang == 'python':
        return sorted(set(keyword.kwlist + keyword.softkwlist + dir(builtins) + PYTHON_TEMPLATE_NAMES))

    # '-dD' keeps macro definitions in the preprocessor output, so this finds macros as well as
    # functions, types and variables
    includes = ''.join(f'#include <{h}>\n' for h in C_HEADERS)
    result = subprocess.run(['gcc', '-E', '-dD', '-P', '-x', 'c', '-'], input=includes, capture_output=True,
                            text=True, check=True, timeout=GCC_TIMEOUT_SECS)
    predefined = subprocess.run(['gcc', '-E', '-dM', '-x', 'c', '-'], input='', capture_output=True,
                                text=True, check=True, timeout=GCC_TIMEOUT_SECS)
    found = re.findall(r'\b[A-Za-z_]\w*', result.stdout + predefined.stdout)
    return sorted(set(found + C_KEYWORDS + C_TEMPLATE_NAMES))

def names_worker(lang, names, tmpdir):
    """
    :return: tuple of (number of cases, [(problem, name, arguments), ...])
    """
    # duckargs checks whether values are existing files, so run in an empty directory
    os.chdir(tmpdir)
    cases = 0
    failures = []
    for name in names:
        # Flags, options and positionals include different headers, and declare different variables
        for args in ([name], ['-a', f'--{name}'], ['-a', f'--{name}', 'x,y']):
            cases += 1
            problem = CHECKS[lang](args)
            if problem is not None:
                failures.append((problem, name, args))

    return cases, failures


# --- Reporting

def _shell_quote(arg):
    """
    Quote an argument for bash / zsh, with anything unprintable as an escape sequence
    """
    if arg.isascii() and arg.isprintable():
        return shlex.quote(arg)

    escapes = {0x5c: '\\\\', 0x27: "\\'"}
    # Octal, since unlike hex it cannot run into the characters that follow it
    return "$'" + ''.join(escapes.get(b) or (chr(b) if 0x20 <= b < 0x7f else f'\\{b:03o}')
                          for b in arg.encode('utf-8', 'surrogateescape')) + "'"

def _print_finding(lang, problem, args):
    print(f"\n  {problem}")
    print(f"      duckargs-{lang} {' '.join(_shell_quote(a) for a in args)}")

def _is_c_implementation_name(name):
    """
    Return True for names that C reserves for the compiler and standard library, e.g. '__FILE__'
    """
    return re.match(r'_[_A-Z]', name) is not None

def _print_name_findings(lang, title, by_problem):
    if not by_problem:
        return

    print(f"\n{title}: {len({n for names in by_problem.values() for n in names})} bad names")
    for problem in sorted(by_problem, key=_severity):
        bad = by_problem[problem]
        _print_finding(lang, problem, next(iter(bad.values())))
        text = f"{len(bad)} name(s): {' '.join(bad)}"
        print(textwrap.fill(text, 100, initial_indent=' ' * 6, subsequent_indent=' ' * 8, break_on_hyphens=False))

def _severity(problem):
    return (['CRASH', 'ERROR', 'WARNING'].index(problem.split(':')[0]), problem)

def _parse_args():
    parser = argparse.ArgumentParser(description="Find arguments that make duckargs generate invalid code")
    parser.add_argument('--lang', choices=['python', 'c', 'both'], default='both')
    parser.add_argument('--seconds', type=float, default=30, help="time for random cases (default: %(default)s)")
    parser.add_argument('--seed', type=int, default=0, help="use a different seed to try different random cases")
    parser.add_argument('--jobs', type=int, default=min(os.cpu_count() or 1, 12),
                        help="number of processes (default: %(default)s)")
    parser.add_argument('--check', action='store_true', help="only check the arguments given after '--'")
    parser.add_argument('args', nargs='*', help="arguments for --check")
    opts = parser.parse_args()

    if opts.check != bool(opts.args):
        parser.error("--check must be used together with arguments to check, after '--'")
    if opts.jobs < 1:
        parser.error("--jobs must be at least 1")
    return opts

def main():
    opts = _parse_args()

    # Do not let the caller's environment affect results. Worker processes inherit this
    os.environ.update({'DUCKARGS_PRINT': '1', 'DUCKARGS_COMMENT': '1', 'COLUMNS': '80'})

    langs = ['python', 'c'] if opts.lang == 'both' else [opts.lang]
    if 'c' in langs and shutil.which('gcc') is None:
        # Fail, instead of skipping C and appearing to have found no bugs
        sys.exit("gcc not found (use '--lang python' to test only python)")

    if opts.check:
        problems = {lang: CHECKS[lang](opts.args) for lang in langs}
        for lang, problem in problems.items():
            print(f"{lang}: {problem or 'OK'}")
        return 1 if any(problems.values()) else 0

    # Checking C is much slower, because it runs gcc, so give it most of the processes
    if len(langs) == 1:
        workers = {langs[0]: opts.jobs}
    else:
        python_jobs = max(1, opts.jobs // 4)
        workers = {'python': python_jobs, 'c': max(1, opts.jobs - python_jobs)}

    names = {lang: _all_names(lang) for lang in langs}
    num_findings = 0

    with tempfile.TemporaryDirectory() as tmpdir, ProcessPoolExecutor(sum(workers.values())) as pool:
        print(f"Checking {' and '.join(f'{len(names[lang])} {lang} names' for lang in langs)}...", flush=True)
        # Small chunks, so that all processes stay busy
        name_jobs = {lang: [pool.submit(names_worker, lang, names[lang][i:i + 20], tmpdir)
                            for i in range(0, len(names[lang]), 20)] for lang in langs}
        name_results = {lang: [j.result() for j in jobs] for lang, jobs in name_jobs.items()}

        print(f"Checking random arguments for {opts.seconds:g} seconds (seed {opts.seed})...", flush=True)
        fuzz_jobs = {lang: [pool.submit(fuzz_worker, lang, opts.seed * 1000 + i, opts.seconds, tmpdir)
                            for i in range(workers[lang])] for lang in langs}
        fuzz_results = {lang: [j.result() for j in jobs] for lang, jobs in fuzz_jobs.items()}

    for lang in langs:
        # Group names by problem. There are hundreds of names like '__FILE__' in the C headers, which
        # nobody is likely to use and which can all be fixed with one rule, so only count those
        by_problem = {}
        implementation_names = {}
        for _, failures in name_results[lang]:
            for problem, name, args in failures:
                if lang == 'c' and _is_c_implementation_name(name):
                    implementation_names.setdefault(name, args)
                else:
                    by_problem.setdefault(problem, {}).setdefault(name, args)

        # Smallest arguments from any worker, for each problem
        found = {}
        for _, worker_found in fuzz_results[lang]:
            for problem, args in worker_found.items():
                if problem not in found or _size(args) < _size(found[problem]):
                    found[problem] = args

        print(f"\n=== {lang}: {sum(n for n, _ in name_results[lang])} name cases, "
              f"{sum(n for n, _ in fuzz_results[lang])} random cases")

        _print_name_findings(lang, "Names", by_problem)
        if implementation_names:
            examples = ' '.join(list(implementation_names)[:5])
            print(f"\nNames starting with '__' or '_A' to '_Z' (reserved by the C standard): "
                  f"{len(implementation_names)} bad names, e.g. {examples}")

        print(f"\nRandom: {len(found)} distinct problems")
        for problem in sorted(found, key=_severity):
            _print_finding(lang, problem, found[problem])

        num_findings += len(by_problem) + len(implementation_names) + len(found)

    return 1 if num_findings else 0

if __name__ == "__main__":
    sys.exit(main())
