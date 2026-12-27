Contributions are welcome, please open a pull request at <https://github.com/eriknyquist/duckargs/pulls>.
You will need to install packages required for development by doing `pip install -r dev_requirements.txt`.

Please ensure that all existing tests pass, new test(s) are added if required, and the code coverage
check passes.

1. Run tests with `python -m unittest discover tests -v`.
1. Run tests and and generate code coverage report with `python code_coverage.py`
  (this script will report an error if coverage is below 95%)

There is also a fuzzer, which looks for arguments that make duckargs generate invalid Python or C code.
Run it with `python tests/fuzz_duckargs.py` (requires gcc, unless you pass `--lang python`), and see the
top of that file for more details. It is not run as part of the tests.

If you have any questions about / need help with contributions or tests, please
contact Erik at eknyquist@gmail.com.
