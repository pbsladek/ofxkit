.PHONY: release release-build release-preflight release-runs release-watch

release:
	bash scripts/release.sh

release-build:
	uv lock --check
	uv build --no-sources --clear --out-dir build/release/dist
	uv export --locked --no-dev --format cyclonedx1.5 --output-file build/release/ofxkit.cdx.json > /dev/null

release-preflight: release-build
	uv run --locked python -m scripts.release prepare --preview

release-runs:
	gh run list --workflow release.yml

release-watch:
	gh run watch "$$RUN_ID" --exit-status
