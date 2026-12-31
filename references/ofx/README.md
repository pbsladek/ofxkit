# Official OFX references

The [Financial Data Exchange OFX Work Group](https://financialdataexchange.org/about-fdx/ofx-work-group/)
publishes the specifications and schemas for the seven data versions
supported by ofxkit. The downloads are optional. Parsing, tests and builds
work without them. See the [standards guide](../../docs/standards.md) for
the statement features covered by the validator.

| OFX | FDX specification | FDX schema | Statement entry point |
| --- | --- | --- | --- |
| 1.0.2 | [Word documents and DTDs](https://financialdataexchange.org/wp-content/uploads/2025/12/ofx1.0.2spec.zip) | Same ZIP | `OFXMAIN.DTD` |
| 1.0.3 | [Word documents and DTDs](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX1.0.3.zip) | Same ZIP | `ofxmain.dtd` |
| 1.6 | [PDF and DTD](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX1.6.zip) | Same ZIP | `ofx160.dtd` |
| 2.0.3 | [PDF and schema ZIP](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX2.0.3.zip) | Nested ZIP | `OFXClassic_Protocol.xsd` |
| 2.1.1 | [PDF and schema ZIP](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX2.1.1.zip) | Nested ZIP | `OFX2_Protocol.xsd` |
| 2.2 | [PDF](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX-2.2.pdf) | [XSDs](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX-2.2.0-schema.zip) | `OFX2_Protocol.xsd` |
| 2.3 | [Banking PDF](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX-Banking-Specification-v2.3.pdf) | [XSDs](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX.v2.3.zip) | `OFX2_Protocol.xsd` |

## Offline use

Git ignores everything in this directory except this index and
[SHA256SUMS](SHA256SUMS). For offline reference, save all nine original
downloads under `references/ofx/<version>/` using the paths in the checksum
file. For example, save the 2.3 schemas as `references/ofx/2.3/OFX.v2.3.zip`.
Verify the set from the repository root.

```sh
uv run --offline --locked python scripts/ofx_references.py
```

To unpack the DTDs, XSDs and archived PDFs, choose a new directory under
`build/`. The command verifies all downloads before writing any files. The
Word documents remain in their archives. Keep macros disabled.

```sh
uv run --offline --locked python scripts/ofx_references.py --extract build/ofx
xmllint --nonet --noout --schema build/ofx/2.3/OFX2_Protocol.xsd example.xml
```

Use a synthetic XML statement for `example.xml` and match the schema to
its declared data version. The runtime validator uses the packaged
[statement rules](../../src/ofxkit/_validation/statement_rules.json) and never
loads these downloads.

## Provenance and reuse

The checksums record the copies retrieved for this project and detect
changes since retrieval.

Preserve the original publisher notices. These third-party materials are
outside ofxkit's MIT license and excluded from Python distributions.
Review the [FDX website terms](https://financialdataexchange.org/wp-content/uploads/2025/12/FDX-Website-Terms-of-Use-TC-8-12-2024.pdf#page=2)
and the notices in each release before redistributing any downloads.

For updates, verify the release on the OFX Work Group page, inspect the
archive inventory and compare the changed definitions. Keep each version
separate. Update this index and the checksums together, then run the
offline checks and the relevant statement tests.
