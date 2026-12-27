import os
import shutil
import string
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from duckargs import generate_python_code, generate_c_code, process_args, ArgType, _is_c_reserved_str


TEST_DATA_DIR = os.path.join(os.path.dirname(__file__), "test_data")

class TestDuckargs(unittest.TestCase):
    def setUp(self):
        # Set default env. var values. The whole environment is restored after each test,
        # including any changes made by the test itself
        env_patcher = mock.patch.dict(os.environ, {"DUCKARGS_PRINT": "1", "DUCKARGS_COMMENT": "1"})
        env_patcher.start()
        self.addCleanup(env_patcher.stop)

    def _run_python_test(self, test_dir_name):
        test_dir_path = os.path.join(TEST_DATA_DIR, test_dir_name)
        expected_python_path = os.path.join(test_dir_path, "expected_python.txt")
        args_path = os.path.join(test_dir_path, "args.txt")

        with open(args_path, 'r') as fh:
            args = fh.read().strip().split()

        with open(expected_python_path, 'r') as fh:
            expected_python = fh.read().strip()

        generated_python = generate_python_code(args).strip()
        self.assertEqual(generated_python, expected_python)

    def _run_c_test(self, test_dir_name):
        test_dir_path = os.path.join(TEST_DATA_DIR, test_dir_name)
        expected_c_path = os.path.join(test_dir_path, "expected_c.txt")
        args_path = os.path.join(test_dir_path, "args.txt")

        with open(args_path, 'r') as fh:
            args = fh.read().strip().split()

        with open(expected_c_path, 'r') as fh:
            expected_c = fh.read().strip()

        generated_c = generate_c_code(args).strip()
        self.assertEqual(generated_c, expected_c)

    def test_readme_example_c(self):
        self._run_c_test("readme_example")

    def test_readme_example_python(self):
        self._run_python_test("readme_example")

    def test_flags_only_c(self):
        self._run_c_test("flags_only")

    def test_flags_only_python(self):
        self._run_python_test("flags_only")

    def test_positional_only_c(self):
        self._run_c_test("positional_only")

    def test_positional_only_python(self):
        self._run_python_test("positional_only")

    def test_options_only_c(self):
        self._run_c_test("options_only")

    def test_options_only_python(self):
        self._run_python_test("options_only")

    def test_normalize_names_c(self):
        self._run_c_test("normalize_names")

    def test_normalize_names_python(self):
        self._run_python_test("normalize_names")

    def test_digit_leading_options_python(self):
        code = generate_python_code(['duckargs', '-n', '--32-bit', '8', '-d', '--3d'])
        result = subprocess.run([sys.executable, '-c', code, '--32-bit', '16', '--3d'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ['16', 'True'])

    @unittest.skipIf(shutil.which('gcc') is None, "gcc not available")
    def test_digit_leading_options_c(self):
        code = generate_c_code(['duckargs', '-n', '--32-bit', '8', '-d', '--3d'])
        with tempfile.TemporaryDirectory() as tmpdir:
            exe_path = self._compile_c(code, tmpdir)
            result = subprocess.run([exe_path, '--32-bit', '16', '--3d'], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), ['32_bit: 16', '3d: true'])

    def test_digit_leading_options_collision(self):
        for gen in (generate_python_code, generate_c_code):
            with self.assertRaisesRegex(ValueError, "Option 'opt_3d' was defined more than once"):
                gen(['duckargs', '-d', '--3d', '-o', '--opt-3d'])

    def test_many_opts_c(self):
        self._run_c_test("many_opts")

    def test_many_opts_python(self):
        self._run_python_test("many_opts")

    def test_choices_c(self):
        self._run_c_test("choices")

    def test_choices_python(self):
        self._run_python_test("choices")

    def test_hex_c(self):
        self._run_c_test("hex")

    def test_hex_python(self):
        self._run_python_test("hex")

    def test_positional_values_c(self):
        self._run_c_test("positional_values")

    def test_positional_values_python(self):
        self._run_python_test("positional_values")

    def test_negative_int_c(self):
        self._run_c_test("negative_int")

    def test_negative_int_python(self):
        self._run_python_test("negative_int")

    def test_negative_hex_c(self):
        self._run_c_test("negative_hex")

    def test_negative_hex_python(self):
        self._run_python_test("negative_hex")

    def test_reserved_words_python_python(self):
        self._run_python_test("reserved_words_python")

    def test_reserved_words_python_c(self):
        self._run_c_test("reserved_words_python")

    def test_reserved_words_python_positional_python(self):
        self._run_python_test("reserved_words_python_positional")

    def test_reserved_words_python_generated_code_runs(self):
        # Generated code must store renamed options under the name it later reads
        os.environ["DUCKARGS_COMMENT"] = "0"
        code = generate_python_code(['duckargs', 'float', '-i', '--int', '5', '-c', '--class'])
        result = subprocess.run([sys.executable, '-c', code, 'posval', '-i', '7', '--class'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ['posval', '7', 'True'])

    # Values containing characters that must be escaped in generated code
    SPECIAL_CHARS_ARGS = ['duckargs', '-n', '--name', "it's", '-q', '--quote', 'say"hi"',
                          '-p', '--path', 'C:\\dir\\', '-m', '--mode', '100%,b"c',
                          '-l', '--line', 'two\nlines']

    SPECIAL_CHARS_DEFAULTS = ["it's", 'say"hi"', 'C:\\dir\\', '100%', 'two\nlines']

    def test_numeric_type_detection(self):
        # Values are only numeric if they are valid literals in both python and C
        expected_types = {
            ArgType.INT: ['0', '-0', '+5', '-12', '123', '0x1F', '-0X1f'],
            ArgType.FLOAT: ['1.5', '1e5', '1E-3', '.5', '5.', '012.5', '2.5e+3'],
            ArgType.STRING: ['nan', 'inf', 'Infinity', '1_000', '1_000.5', '0x_1f', '012',
                             '007', ' 5', '٣', '0x', '1e', '.', '1.5.5'],
        }

        for argtype, values in expected_types.items():
            for value in values:
                with self.subTest(value=value):
                    opts = process_args(lambda x: False, ['duckargs', '-v', '--val', value])
                    self.assertEqual(opts[0].type, argtype)

    def test_non_numeric_values_generated_code_runs(self):
        values = ['nan', 'inf', '1_000', '012']
        args = ['duckargs']
        for i, value in enumerate(values):
            args += [f'-{chr(ord("a") + i)}', value]

        code = generate_python_code(args)
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), values)

    def test_special_chars_python_generated_code_runs(self):
        code = generate_python_code(self.SPECIAL_CHARS_ARGS)
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '\n'.join(self.SPECIAL_CHARS_DEFAULTS) + '\n')

        result = subprocess.run([sys.executable, '-c', code, '-m', 'b"c'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[3], 'b"c')

    @unittest.skipIf(shutil.which('gcc') is None, "gcc not available")
    def test_special_chars_c_generated_code_runs(self):
        code = generate_c_code(self.SPECIAL_CHARS_ARGS)

        with tempfile.TemporaryDirectory() as tmpdir:
            src_path = os.path.join(tmpdir, 'prog.c')
            exe_path = os.path.join(tmpdir, 'prog')
            with open(src_path, 'w') as fh:
                fh.write(code)

            result = subprocess.run(['gcc', '-Wall', '-Werror', '-o', exe_path, src_path],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

            result = subprocess.run([exe_path], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = ''.join([f"{name}: {val}\n" for name, val in
                                zip(['name', 'quote', 'path', 'mode', 'line'], self.SPECIAL_CHARS_DEFAULTS)])
            self.assertEqual(result.stdout.strip(), expected.strip())

            result = subprocess.run([exe_path, '-m', 'b"c'], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('mode: b"c\n', result.stdout)

            result = subprocess.run([exe_path, '-m', 'bogus'], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("must be one of ['100%', 'b\"c']", result.stdout)

    @unittest.skipIf(shutil.which('gcc') is None, "gcc not available")
    def test_c_trigraphs(self):
        # Trigraphs in values must not be replaced, or cause compiler warnings
        values = [f'a??{c}b' for c in "=/'()!<>-"] + ['????/', '??/??/', '\\??/', '??/', '??', 'what?']
        args = ['duckargs']
        expected = []
        for short, value in zip(string.ascii_letters, values):
            args += [f'-{short}', value]
            expected.append(f'{short}: {value}')

        # Choices are also used in usage text and error messages
        args += ['-Z', "x??,??/,y"]
        expected.append('Z: ??/')

        with tempfile.TemporaryDirectory() as tmpdir:
            # gcc only replaces trigraphs if a specific C standard is selected
            for i, extra_args in enumerate(([], ['-std=c99'])):
                with self.subTest(extra_args=extra_args):
                    exe_path = self._compile_c(generate_c_code(args), tmpdir, f'prog{i}', extra_args)
                    result = subprocess.run([exe_path, '-Z', '??/'], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertEqual(result.stdout.splitlines(), expected)

                    result = subprocess.run([exe_path, '-h'], capture_output=True, text=True)
                    self.assertIn('[x??|??/|y]', result.stdout)

                    result = subprocess.run([exe_path, '-Z', 'bad'], capture_output=True, text=True)
                    self.assertIn("must be one of ['x??', '??/', 'y']", result.stdout)

    # Help option scenarios: (duckargs args, [(program args, expected stdout substring), ...]).
    # Every program invocation is expected to exit with status 0.
    HELP_SCENARIOS_COMMON = [
        # No conflict: both -h and --help show help
        (['-v', '--verbose'], [(['-h'], 'USAGE'), (['--help'], 'USAGE'), (['--verbose'], 'true')]),
        # User claims -h: -h is the user's option, --help still shows help
        (['-h', '--host', 'x', '-v', '--verbose'], [(['-h', 'myhost'], 'myhost'), (['--help'], 'USAGE')]),
        # User claims --help: --help is the user's option, -h still shows help
        (['-x', '--help'], [(['--help'], 'true'), (['-h'], 'USAGE')]),
        # User claims both: no help option is added
        (['-h', '--host', 'x', '-q', '--help'], [(['-h', 'z'], 'z'), (['--help'], 'true')]),
    ]

    HELP_SCENARIOS_C = HELP_SCENARIOS_COMMON + [
        # Only positional arguments: -h / --help anywhere, negative numbers still accepted
        (['pos', '5'], [(['-h'], 'USAGE'), (['--help'], 'USAGE'), (['a', '7', '-h'], 'USAGE'), (['a', '-5'], '-5')]),
        # Two positional arguments, and only '-h' (no long options, so no '--help')
        # (options go before positional args: plain getopt() only permutes argv on glibc)
        (['a', 'b', '-v'], [(['-h'], 'USAGE'), (['-v', 'x', 'y'], 'true')]),
    ]

    def _check_help_scenario_output(self, cmd, expected):
        result = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # Python prints 'True' / 'usage:', C prints 'true' / 'USAGE:'
        self.assertIn(expected.lower(), result.stdout.lower())

    def test_help_option_python(self):
        for duckargs_args, checks in self.HELP_SCENARIOS_COMMON:
            code = generate_python_code(['duckargs'] + duckargs_args)
            for prog_args, expected in checks:
                with self.subTest(duckargs_args=duckargs_args, prog_args=prog_args):
                    self._check_help_scenario_output([sys.executable, '-c', code] + prog_args, expected)

    def _compile_c(self, code, tmpdir, name='prog', extra_args=()):
        """
        Compile generated C code with gcc, and return the path to the executable
        """
        src_path = os.path.join(tmpdir, f'{name}.c')
        exe_path = os.path.join(tmpdir, name)
        with open(src_path, 'w') as fh:
            fh.write(code)

        result = subprocess.run(['gcc', '-Wall', '-Werror', *extra_args, '-o', exe_path, src_path],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return exe_path

    @unittest.skipIf(shutil.which('gcc') is None, "gcc not available")
    def test_help_option_c(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            for i, (duckargs_args, checks) in enumerate(self.HELP_SCENARIOS_C):
                exe_path = self._compile_c(generate_c_code(['duckargs'] + duckargs_args), tmpdir, f'prog{i}')

                for prog_args, expected in checks:
                    with self.subTest(duckargs_args=duckargs_args, prog_args=prog_args):
                        self._check_help_scenario_output([exe_path] + prog_args, expected)

    @unittest.skipIf(shutil.which('gcc') is None, "gcc not available")
    def test_c_invalid_option(self):
        # Unknown options, and options missing their argument, must print usage and fail
        with tempfile.TemporaryDirectory() as tmpdir:
            exe_path = self._compile_c(generate_c_code(['duckargs', 'pos', '-n', '--num', '3', '-v']), tmpdir)

            for prog_args in (['a', '-z'], ['a', '-n'], ['a', '--bogus'], ['a', '--num']):
                with self.subTest(prog_args=prog_args):
                    result = subprocess.run([exe_path] + prog_args, capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('USAGE', result.stdout)
                    self.assertNotIn('pos: a', result.stdout)

    def _run_cli(self, entry_point, args):
        """
        Run a duckargs CLI entry point in a separate process, and return the result
        """
        code = f"import sys; from duckargs.__main__ import {entry_point}; sys.argv = sys.argv[1:]; {entry_point}()"
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return subprocess.run([sys.executable, '-c', code, entry_point] + args, capture_output=True,
                              text=True, cwd=repo_root)

    def test_cli_exit_status(self):
        for entry_point in ('duckargs_python', 'duckargs_c'):
            with self.subTest(entry_point=entry_point):
                # Invalid arguments: error on stderr, nothing on stdout, non-zero exit status
                result = self._run_cli(entry_point, ['--foo'])
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                self.assertIn('Error: long option (--foo) is not allowed without short option', result.stderr)

                # Valid arguments: generated code on stdout, zero exit status
                result = self._run_cli(entry_point, ['-a', '--apple', '5'])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('apple', result.stdout)
                self.assertNotIn(entry_point, result.stdout)
                self.assertEqual(result.stderr, '')

                # No arguments: usage text, zero exit status
                result = self._run_cli(entry_point, [])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('Erik K. Nyquist', result.stdout)

    def test_non_utf8_arguments(self):
        # '\udcff' is how python represents the byte 0xff in sys.argv
        for gen in (generate_python_code, generate_c_code):
            for args in (['\udcff'], ['-a', '\udcff'], ['-a', 'x,\udcff'], ['-\udcff'], ['-a', '--foo\udcff']):
                with self.subTest(gen=gen.__name__, args=ascii(args)):
                    with self.assertRaisesRegex(ValueError, "is not valid UTF-8 text"):
                        gen(['duckargs'] + args)

            # Other non-ASCII characters are allowed
            self.assertIn('caf\u00e9 \U0001f600', gen(['duckargs', '-a', 'caf\u00e9 \U0001f600']))

    @unittest.skipIf(os.name == 'nt', "arguments are not bytes on Windows")
    def test_cli_non_utf8_arguments(self):
        for entry_point in ('duckargs_python', 'duckargs_c'):
            with self.subTest(entry_point=entry_point):
                result = self._run_cli(entry_point, ['-a', '\udcff'])
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                self.assertIn(r"Error: argument ('\udcff') is not valid UTF-8 text", result.stderr)

    def test_positional_numbering_not_affected_by_previous_error(self):
        # A failed call must not affect the generated names in the next call
        for gen in (generate_python_code, generate_c_code):
            with self.subTest(gen=gen.__name__):
                self.assertRaises(ValueError, gen, ['duckargs', '1', '2', '--bad'])
                code = gen(['duckargs', '3'])
                self.assertIn('positional_arg0', code)
                self.assertNotIn('positional_arg1', code)

    def test_default_argv_read_at_call_time(self):
        # When no argv is passed, sys.argv must be read when called, not when duckargs was imported
        os.environ["DUCKARGS_COMMENT"] = "0"
        saved_argv = sys.argv
        try:
            sys.argv = ['duckargs', '-a', '--apple', '5']
            self.assertEqual(generate_python_code(), generate_python_code(['duckargs', '-a', '--apple', '5']))
            self.assertEqual(generate_c_code(), generate_c_code(['duckargs', '-a', '--apple', '5']))
            self.assertIn('apple', generate_python_code())
        finally:
            sys.argv = saved_argv

    def test_choices_parsing(self):
        # Comma-separated string values are parsed into choices, for options and positionals
        opts = process_args(lambda x: False, ['duckargs', 'x,y', 'pos', '-m', '--mode', 'a,b,c',
                                              '-s', 'single', '-i', '5', '-f'])
        self.assertEqual([o.choices for o in opts], [['x', 'y'], None, ['a', 'b', 'c'], None, None, None])

        # The original value is left unchanged
        self.assertEqual(opts[2].value, 'a,b,c')

    def test_reserved_word_rename_collision(self):
        # Renaming a reserved word must not silently collide with another option
        for gen in (generate_python_code, generate_c_code):
            for args in (['duckargs', '-i', '--int', '5', '-j', '--intval', '6'],
                         ['duckargs', '-j', '--intval', '6', '-i', '--int', '5'],
                         ['duckargs', 'int', 'intval']):
                with self.assertRaisesRegex(ValueError, "'int' is a reserved word"):
                    gen(args)

    def test_reserved_words_c_python(self):
        self._run_python_test("reserved_words_c")

    def test_reserved_words_c_c(self):
        self._run_c_test("reserved_words_c")

    def test_env_print_c(self):
        os.environ["DUCKARGS_PRINT"] = "0"
        self._run_c_test("env_print")

    def test_env_print_python(self):
        os.environ["DUCKARGS_PRINT"] = "0"
        self._run_python_test("env_print")

    def test_env_comment_c(self):
        os.environ["DUCKARGS_COMMENT"] = "0"
        self._run_c_test("env_comment")

    def test_env_comment_python(self):
        os.environ["DUCKARGS_COMMENT"] = "0"
        self._run_python_test("env_comment")

    def test_env_all_c(self):
        os.environ["DUCKARGS_COMMENT"] = "0"
        os.environ["DUCKARGS_PRINT"] = "0"
        self._run_c_test("env_all")

    def test_env_all_python(self):
        os.environ["DUCKARGS_COMMENT"] = "0"
        os.environ["DUCKARGS_PRINT"] = "0"
        self._run_python_test("env_all")

    def test_invalid_env_print(self):
        os.environ["DUCKARGS_PRINT"] = "ksfensik"
        self.assertRaises(RuntimeError, generate_python_code, ['duckargs', '-a'])

    def test_invalid_env_comment(self):
        os.environ["DUCKARGS_COMMENT"] = "ksfensik"
        self.assertRaises(RuntimeError, generate_python_code, ['duckargs', '-a'])

    def test_duplicate_names(self):
        self.assertRaises(ValueError, generate_python_code, ['duckargs', '-a', '-a'])
        self.assertRaises(ValueError, generate_python_code, ['duckargs', '-a', '-b', '-a'])
        self.assertRaises(ValueError, generate_python_code, ['duckargs', '-a-a', '-a_a'])
        self.assertRaises(ValueError, generate_python_code, ['duckargs', '-a-a', '-a+a'])
        self.assertRaises(ValueError, generate_python_code, ['duckargs', '-a', '--aye', '-b', '-a', '--aye'])
        self.assertRaises(ValueError, generate_python_code, ['duckargs', 'pos1', 'pos1'])
        self.assertRaises(ValueError, generate_python_code, ['duckargs', '-a', '--aye', '6', '-b', '--aye'])

    def test_longopt_without_shortopt(self):
        self.assertRaises(ValueError, generate_python_code, ['duckargs', '--a'])
        self.assertRaises(ValueError, generate_python_code, ['duckargs', '-a', '--apple', '3', '--ya'])
        self.assertRaises(ValueError, generate_python_code, ['duckargs', 'a', 'b', 'c', '--apple'])

    def test_shortopt_too_long(self):
        self.assertRaises(ValueError, generate_python_code, ['duckargs', '-rr'])
        self.assertRaises(ValueError, generate_python_code, ['duckargs', '-a', '--apple', '3', '-ya'])
        self.assertRaises(ValueError, generate_python_code, ['duckargs', 'a', 'b', 'c', '-apple'])

    def test_option_without_usable_characters(self):
        # Options with no characters that can be used in a variable name must be rejected
        for gen in (generate_python_code, generate_c_code):
            for args in (['-'], ['-?'], ['-\t'], ['- ', '--a'], ['-\u00e9', '--name', '5'], ['a', '-', '5']):
                with self.subTest(gen=gen.__name__, args=args):
                    with self.assertRaisesRegex(ValueError, "short option .* must be a letter, number or underscore"):
                        gen(['duckargs'] + args)

            for args in (['-a', '--'], ['-a', '---'], ['-a', '--?'], ['-a', '--\u00e9', '5']):
                with self.subTest(gen=gen.__name__, args=args):
                    with self.assertRaisesRegex(ValueError, "long option .* must contain at least one letter"):
                        gen(['duckargs'] + args)

            # Unusable characters are still replaced if there are usable ones too
            self.assertIn('foo_bar', gen(['duckargs', '-a', '--foo+bar']))
            self.assertIn("'-_'" if gen is generate_python_code else "case '_':", gen(['duckargs', '-_']))

    @unittest.skipIf(shutil.which('gcc') is None, "gcc not available")
    def test_c_names_used_by_generated_code(self):
        # Option names that clash with names used by the generated code itself, or declared by
        # the headers it includes, must be renamed so the generated code compiles and works
        names = ['main', 'ret', 'argc', 'argv', 'ch', 'endptr', 'optarg', 'optind', 'printf',
                 'exit', 'strlen', 'index', 'stdout', 'EOF', 'true', 'choice_idx']
        args = ['duckargs', '-n', '--num', '7']
        for i, name in enumerate(names):
            args += [f'-{chr(ord("A") + i)}', f'--{name}', str(i)]

        with tempfile.TemporaryDirectory() as tmpdir:
            exe_path = self._compile_c(generate_c_code(args), tmpdir)
            result = subprocess.run([exe_path, '-n', '8'], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            expected = ['num: 8'] + [f'{name}: {i}' for i, name in enumerate(names)]
            self.assertEqual(result.stdout.splitlines(), expected)

    @unittest.skipIf(shutil.which('gcc') is None, "gcc not available")
    def test_c_names_declared_by_headers(self):
        # Types, macros, functions and compiler-specific names must be renamed, for options and
        # for positional arguments (which can include different headers)
        names = ['NULL', 'EXIT_SUCCESS', 'BUFSIZ', 'RAND_MAX', 'SEEK_SET', 'MB_CUR_MAX', 'P_tmpdir',
                 'BIG_ENDIAN', 'uint', 'pid_t', 'off_t', 'fd_set', 'div_t', 'va_list', 'locale_t',
                 'select', 'valloc', 'ffsl', 'getc_unlocked', 'asm', 'linux', 'unix',
                 '_Complex', '_Atomic', '_Alignas', '__FILE__', '__attribute__', '__int8_t']

        options = []
        for i, (short, name) in enumerate(zip(string.ascii_letters, names)):
            options += [f'-{short}', f'--{name}', f'x{i},y']

        with tempfile.TemporaryDirectory() as tmpdir:
            exe_path = self._compile_c(generate_c_code(['duckargs'] + options), tmpdir, 'options')
            result = subprocess.run([exe_path, '--uint', 'y'], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            # Only the variables are renamed, not the options, or the names that are printed
            expected = [f"{name}: {'y' if name == 'uint' else f'x{i}'}" for i, name in enumerate(names)]
            self.assertEqual(result.stdout.splitlines(), expected)

            exe_path = self._compile_c(generate_c_code(['duckargs'] + names), tmpdir, 'positionals')
            result = subprocess.run([exe_path] + names, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.splitlines(), [f'{name}: {name}' for name in names])

    # Names only declared by recent C libraries, or if _GNU_SOURCE is defined
    EXTENSION_NAMES = ['basename', 'strcasestr', 'strchrnul', 'memmem', 'mempcpy', 'fopencookie', 'strfromd',
                       'cookie_io_functions_t', 'off64_t', 'qsort_r', 'SEEK_DATA', 'call_once', 'once_flag',
                       'ONCE_FLAG_INIT', 'free_sized', 'memalignment', 'memset_explicit']

    def test_c_extension_names_renamed(self):
        # Checked without a compiler, since most installed C libraries only declare some of these
        opts = process_args(_is_c_reserved_str, ['duckargs'] + self.EXTENSION_NAMES)
        self.assertEqual([o.var_name for o in opts], [f'{name}val' for name in self.EXTENSION_NAMES])

    @unittest.skipIf(shutil.which('gcc') is None, "gcc not available")
    def test_c_extension_names_compile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            exe_path = self._compile_c(generate_c_code(['duckargs'] + self.EXTENSION_NAMES), tmpdir,
                                       extra_args=['-D_GNU_SOURCE'])
            result = subprocess.run([exe_path] + self.EXTENSION_NAMES, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.splitlines(), [f'{name}: {name}' for name in self.EXTENSION_NAMES])

    def test_c_implementation_names_only(self):
        # Similar names that C does not reserve are not renamed
        opts = process_args(_is_c_reserved_str, ['duckargs', '_Foo', '__foo', '_foo', '_', 'foo__Bar'])
        self.assertEqual([o.var_name for o in opts], ['_Fooval', '__fooval', '_foo', '_', 'foo__Bar'])

    @unittest.skipIf(shutil.which('gcc') is None, "gcc not available")
    def test_c_choices_option_named_i(self):
        # The choices check loop must not hide an option named 'i'
        with tempfile.TemporaryDirectory() as tmpdir:
            exe_path = self._compile_c(generate_c_code(['duckargs', '-i', 'a,b']), tmpdir)
            for prog_args, succeeds, expected in ((['-i', 'b'], True, 'i: b'),
                                                  (['-i', 'c'], False, "must be one of ['a', 'b']")):
                with self.subTest(prog_args=prog_args):
                    result = subprocess.run([exe_path] + prog_args, capture_output=True, text=True)
                    # Only check for zero / non-zero, since 'return -1' from main() gives a
                    # different exit status on each platform (255 on Linux, 4294967295 on Windows)
                    self.assertEqual(result.returncode == 0, succeeds, result.stdout + result.stderr)
                    self.assertIn(expected, result.stdout)

    @unittest.skipIf(shutil.which('gcc') is None, "gcc not available")
    def test_c_choices_array_name_clash(self):
        # The array of choices for 'a' is normally named 'a_choices', which must not clash with
        # other options or positionals, or with the arrays for other options
        scenarios = [
            (['-a', 'x,y', '-b', '--a_choices'],
             ['-a', 'y', '-b'], ['a: y', 'a_choices: true']),
            (['-b', '--a-choices', '5', '-a', 'x,y'],
             ['-a', 'y'], ['a_choices: 5', 'a: y']),
            (['-a', 'x,y', '-b', '--a_choices', 'p,q', '-c', '--a_choicesval', 'r,s'],
             ['-a', 'y', '-b', 'q', '-c', 's'], ['a: y', 'a_choices: q', 'a_choicesval: s']),
            (['a_choices', '-a', 'x,y'],
             ['-a', 'y', 'foo'], ['a_choices: foo', 'a: y']),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            for i, (duckargs_args, prog_args, expected) in enumerate(scenarios):
                with self.subTest(duckargs_args=duckargs_args):
                    exe_path = self._compile_c(generate_c_code(['duckargs'] + duckargs_args), tmpdir, f'prog{i}')
                    result = subprocess.run([exe_path] + prog_args, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertEqual(result.stdout.splitlines(), expected)

                    # Choices are still enforced
                    result = subprocess.run([exe_path, '-a', 'bad', 'foo'], capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("must be one of ['x', 'y']", result.stdout)

        # The usual name is used if there is no clash
        self.assertIn('static char *a_choices[] =', generate_c_code(['duckargs', '-a', 'x,y']))

    def test_negative_and_exponent_float_values(self):
        # Negative floats are option values, and numeric positional values are not modified
        opts = process_args(lambda x: False, ['duckargs', '1e-5', '-1.5', '-f', '--fval', '-2.5', '-g', '-1e-3'])
        self.assertEqual([(o.var_name, o.value, o.type) for o in opts],
                         [('positional_arg0', '1e-5', ArgType.FLOAT), ('positional_arg1', '-1.5', ArgType.FLOAT),
                          ('fval', '-2.5', ArgType.FLOAT), ('g', '-1e-3', ArgType.FLOAT)])

        # Non-numeric positional values still have dashes replaced, for use as a name
        opts = process_args(lambda x: False, ['duckargs', 'some-name'])
        self.assertEqual(opts[0].var_name, 'some_name')

    def test_negative_float_python_generated_code_runs(self):
        code = generate_python_code(['duckargs', '-f', '--fval', '-2.5'])
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '-2.5')

    @unittest.skipIf(shutil.which('gcc') is None, "gcc not available")
    def test_negative_float_c_generated_code_runs(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            exe_path = self._compile_c(generate_c_code(['duckargs', '-f', '--fval', '-2.5']), tmpdir)
            result = subprocess.run([exe_path], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), 'fval: -2.5000')

    def test_positional_choices_python(self):
        # Choices must be enforced for positional arguments, as they are in C
        code = generate_python_code(['duckargs', 'red,green'])
        self.assertIn("choices=['red', 'green']", code)

        result = subprocess.run([sys.executable, '-c', code, 'green'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'green')

        result = subprocess.run([sys.executable, '-c', code, 'blue'], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('invalid choice', result.stderr)

    def test_choices_whitespace_python_usage(self):
        # Whitespace in choices must not make argparse fail when it wraps long usage text
        os.environ["COLUMNS"] = "80"
        long_choice = 'x' * 70
        for choice, shown in (('a\nb', r'a\nb'), ('a\tb', r'a\tb'), ('a  b', r'a\x20 b'), ('a\u2028b', r'a\u2028b'),
                              ('\n', r'\n'), ('  ', r'\x20 '), ('a [] b', r'a\x20[]\x20b'),
                              ('a b', 'a b'), ('a (b) c', 'a (b) c')):
            for args, prog_args in ((['-m', '--mode', f'{long_choice},{choice}'], ['-m', choice]),
                                    ([f'{long_choice},{choice}'], [choice])):
                with self.subTest(choice=choice, args=args):
                    code = generate_python_code(['duckargs'] + args)

                    result = subprocess.run([sys.executable, '-c', code, '--help'], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(f"{{{long_choice},{shown}}}", result.stdout)

                    # Only the usage text is changed, not the choices
                    result = subprocess.run([sys.executable, '-X', 'utf8', '-c', code] + prog_args,
                                            capture_output=True, encoding='utf-8')
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, choice + '\n')

        # The usage text is only set explicitly if required
        self.assertNotIn('metavar', generate_python_code(['duckargs', '-m', 'a b,c']))

    @unittest.skipIf(shutil.which('gcc') is None, "gcc not available")
    def test_c_invalid_numbers(self):
        # Numeric options and positionals must reject empty values and trailing characters
        with tempfile.TemporaryDirectory() as tmpdir:
            for duckargs_args in (['duckargs', '-n', '5', '-f', '1.5'], ['duckargs', '5', '1.5']):
                exe_path = self._compile_c(generate_c_code(duckargs_args), tmpdir)
                if len(duckargs_args) == 5:
                    bad_args = [['-n', ''], ['-n', '5x'], ['-f', ''], ['-f', '1.5abc']]
                    good_args, expected = ['-n', '-3', '-f', '-2.5'], ['n: -3', 'f: -2.5000']
                else:
                    bad_args = [['', '1.5'], ['5x', '1.5'], ['5', ''], ['5', '1.5abc']]
                    good_args, expected = ['-3', '-2.5'], ['positional_arg0: -3', 'positional_arg1: -2.5000']

                for prog_args in bad_args:
                    with self.subTest(duckargs_args=duckargs_args, prog_args=prog_args):
                        result = subprocess.run([exe_path] + prog_args, capture_output=True, text=True)
                        self.assertNotEqual(result.returncode, 0, result.stdout)
                        self.assertIn('requires a', result.stdout)

                result = subprocess.run([exe_path] + good_args, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stdout.splitlines(), expected)

    def test_c_out_of_range_numbers(self):
        # Numbers that do not fit in the C type must be rejected, not silently changed
        for ctype, values in (('long int', ['9223372036854775808', '-9223372036854775809', '0xFFFFFFFFFFFFFFFF',
                                            '0x8000000000000000', '9' * 5000]),
                              ('float', ['1e999', '-1e999', '1e39', '-3.5e38', '1e-999', '1e-60', '0.1e-60'])):
            for value in values:
                for args in (['-n', '--num', value], [value]):
                    with self.subTest(value=value[:30], args=len(args)):
                        with self.assertRaisesRegex(ValueError, f"out of range for a C '{ctype}'"):
                            generate_c_code(['duckargs'] + args)

        # Python has no such limits for ints
        self.assertIn('default=9223372036854775808', generate_python_code(['duckargs', '-n', '9223372036854775808']))

    @unittest.skipIf(shutil.which('gcc') is None, "gcc not available")
    @unittest.skipIf(os.name == 'nt', "long int has 32 bits on Windows")
    def test_c_largest_and_smallest_numbers(self):
        # Numbers at the limits must compile without warnings, and keep their value
        ints = ['9223372036854775807', '-9223372036854775807', '-9223372036854775808',
                '0x7FFFFFFFFFFFFFFF', '-0x8000000000000000', '-0x80000000', '-0XFFFFFFFF', '-0x7FFFFFFF',
                '-0x100000000', '0xFFFFFFFF', '-0', '+5']
        floats = [('3.4028234e38', '340282346638528859811704183484516925440.0000'),
                  ('-3.4028234e38', '-340282346638528859811704183484516925440.0000'),
                  ('1e-45', '0.0000'), ('0.0', '0.0000'), ('0e999', '0.0000')]

        args = ['duckargs']
        expected = []
        for short, value, shown in zip(string.ascii_letters, ints + [f[0] for f in floats],
                                       [str(int(i, 0)) for i in ints] + [f[1] for f in floats]):
            args += [f'-{short}', value]
            expected.append(f'{short}: {shown}')

        with tempfile.TemporaryDirectory() as tmpdir:
            exe_path = self._compile_c(generate_c_code(args), tmpdir)
            result = subprocess.run([exe_path], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), expected)

    @unittest.skipIf(shutil.which('gcc') is None, "gcc not available")
    def test_c_negative_positional_after_double_dash(self):
        # With options, getopt needs '--' before a negative positional value (documented in README)
        with tempfile.TemporaryDirectory() as tmpdir:
            exe_path = self._compile_c(generate_c_code(['duckargs', '5', '-v']), tmpdir)
            result = subprocess.run([exe_path, '-v', '--', '-5'], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.splitlines(), ['positional_arg0: -5', 'v: true'])

    def test_duplicate_longopt(self):
        opts = process_args(lambda x: False, ['duckargs', '-a', '--foo', '-b', '--bar'])
        self.assertEqual([o.longopt for o in opts], ['--foo', '--bar'])
        self.assertRaises(ValueError, process_args, lambda x: False, ['duckargs', '-a', '--foo', '-b', '--foo'])
