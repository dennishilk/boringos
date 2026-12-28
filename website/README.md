# Website data / Website-Daten

This directory is the versioned source for Dennis's separate website integration.
It does not publish to Worldnode, change the existing website, create a release,
or write to Git during CI. Files are UTF-8. Schema version 1 is additive.

| File | Meaning |
| --- | --- |
| status.json | Reviewed facts, kernel version, milestone, physical reference, features, boundaries, latest reviewed host/QEMU/CI evidence. Each evidence date and SHA is explicit. |
| roadmap.json | Ordered plans and priorities; not promises or dates. |
| build-info.json | Historical verified build snapshot, not an assertion about HEAD. |
| changelog-de.md / changelog-en.md | Human-readable project chronology. |
| screenshots/index.json | Actual QEMU capture provenance, original PPM digest, PNG digest, dimensions and captions. PNGs are lossless conversions. |
| export.py | Produces a single JSON document with existing schema_version/repository/branch/commit fields unchanged. |
| ci-build-info.py | Emits build-info.json inside each successful Live ISO artifact, never into Git. |

`versions.boringos: null` means no separate BoringOS release/version is
assigned; display the actual kernel version. `physical_reference` refers only
to the recorded historical hardware test (day precision), not HEAD. Features
with state `physical-reference` were physically tested at an earlier reference.
`status.evidence` refers to its specific commit, not a future one. The
`last_reviewed_evidence_matches_head` field prevents conflating them.

## Existing consumer / Bestehende Anbindung

From a clean full clone of the project's main branch (Python 3.9+):

```sh
git pull --ff-only
python3 website/export.py
```

This does not require network access beyond the pull. The JSON is written to
stdout; use a temporary file and atomic rename on the consumer side only after
a successful exit. The top-level commit SHA, date (UTC), subject and URL are
computed from the checked-out Git commit. Use `latest_verified_live_build`
separately. The fallback committed snapshot is deliberately historical and may
expire. Never display it as a new build merely because HEAD changed. Do not
display a download as active if `artifact_within_retention_window` is false;
even an unexpired artifact can be removed early by GitHub. Authentication is
required; there is no permanent download promise.

### Fresh CI build data (optional, using existing GitHub access)

The existing Live ISO action produces `build-info.json` inside the ZIP only
after the host and all six QEMU checks pass. No workflow writes a commit.
The generated JSON describes only that job, not all other workflows. The
consumer can select the latest completed successful **push** run of
`live-iso.yml` on main (not a PR or manual run), then fetch its matching
unexpired artifact and the two GitHub API metadata objects. Example selection
commands (GitHub CLI installed and independently authenticated; no secrets
in the resulting feed):

```sh
set -eu
repo=dennishilk/boringos
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
run=$(gh api "repos/$repo/actions/workflows/live-iso.yml/runs?branch=main&event=push&status=success" --jq '.workflow_runs[0].id')
case "$run" in ''|*[!0-9]*) exit 1 ;; esac
gh api "repos/$repo/actions/runs/$run" > "$tmp/run.json"
head=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["head_sha"])' "$tmp/run.json")
artifact=$(gh api "repos/$repo/actions/runs/$run/artifacts?name=BoringOS-Live-$head" --jq '.artifacts[] | select(.expired == false) | .id')
case "$artifact" in ''|*[!0-9]*) exit 1 ;; esac
gh api "repos/$repo/actions/artifacts/$artifact" > "$tmp/artifact.json"
gh api "repos/$repo/actions/artifacts/$artifact/zip" > "$tmp/live.zip"
python3 website/export.py --ci-zip "$tmp/live.zip" --run-json "$tmp/run.json" --artifact-json "$tmp/artifact.json"
```

Store temporary inputs **outside** the checkout. Verify that exactly one run
and artifact ID were selected and all commands succeeded; if missing, expired,
rate-limited or inaccessible, use the historical fallback without claiming
that HEAD passed. The importer checks the run event/branch/conclusion,
artifact/run SHA/name, ancestry, ZIP SHA256 from the API, ISO SHA256 and
test metadata. It fails on mismatched evidence. If a valid newer build exists
but is not yet a full-project CI success, the feed still reports it only as a
Live ISO job success. The complete CI status must be checked for that exact SHA
using the repository's actual push runs separately.

## Deutsch

Die Datenquelle bleibt ausschließlich im BoringOS-Repository. Der bestehende
Website-Feed mit `schema_version: 1` und dem Objekt `commit` bleibt kompatibel.
Der Export trennt den aktuellen Quellcommit, den zuletzt überprüften Live-Build
und die physische M68-Referenz. Nur die vom Nutzer bestätigten Hardwaretests
dürfen physische Abnahme heißen. Die CI schreibt keine Commits.

Die Dateien stehen in beiden Sprachen strukturiert bereit; der optionale
GitHub-Import nutzt ausschließlich erfolgreich abgeschlossene Main-Push-Runs,
prüft tatsächliches ZIP, ISO, Commit und Prüfsumme. Ohne Zugang oder bei einem
abgelaufenen Artefakt bleibt der zuletzt verifizierte historische Stand sichtbar,
nicht als aktueller Download. Aktualisierung auf Worldnode und Darstellung der
beiden Sprachseiten verwaltet Dennis separat.
