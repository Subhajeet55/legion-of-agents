# Contributing

Thanks for helping. Bug reports, fixes and new provider adapters are all welcome.

## Setting up

You need Python 3.10 or newer, and Node.js 20 or newer for the VS Code extension. Neither part has any dependencies to install.

```
pip install -e .
```

## Tests

```
python -m unittest discover -s tests      # the CLI
cd vscode && node --test test/unit        # the extension's helpers
cd vscode && node test/run-integration.js # the extension inside a real VS Code
```

CI runs all three on Linux and Windows, and the CLI tests on macOS too. The tests use fake model servers and a fake GitHub, so they never call a real model, need no keys, and cost nothing.

Before you open a pull request:

- add or change tests for what you changed;
- keep the project free of dependencies; the standard library is enough so far;
- never put a real key, token or personal path in a test, a fixture or a log.

## License

The project is licensed under the Apache License 2.0. By contributing, you agree your contribution is licensed under it too (section 5 of the license).
