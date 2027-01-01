# ofxkit documentation

ofxkit processes local statement files. It supports sign-on responses, account
listings, bank and credit card statements, investment statements and security
lists. Online banking requests, bill payment, tax forms, encryption and
compression are outside its scope.

## Using ofxkit

| Task | Guide |
| --- | --- |
| Check the Python interface, types and exceptions | [Public API](api.md) |
| Look up a cause, category or recovery action | [Error codes](errors.md) |
| Handle a rejected statement or enable debug logging | [Error handling](api.md#handling-a-failure) |
| Load a file, stream or upload | [Reading statements](reading.md) |
| Choose a format or recover a malformed statement | [Formats and modes](reading.md#choosing-a-format-and-mode) |
| Find transactions, balances, positions or securities | [Report fields](models.md) |
| Edit records, change individual tags or save a file | [Writing and editing](writing.md) |
| Work with Intuit identifiers and extensions | [QFX rules](standards.md#qfx) |
| Check OFX versions, validation rules or diagnostic codes | [Standards and diagnostics](standards.md) |
| Review releases, breaking changes and upgrade steps | [Changelog](../CHANGELOG.md) |
| Move from ofxparse or an earlier prototype | [Migration guide](migration.md) |

The examples use files from the repository. Run `uv sync --locked` in the
project root, then start `uv run python`. The package excludes test files.

## Contributing

- [Development, tests and packaging](development.md)
- [Publishing a release](releasing.md)
- [Test data sources and fixture review](fixtures.md)
- [OFX references and offline schema checks](../references/ofx/README.md)
- [Upstream issues and compatibility decisions](upstream.md)
