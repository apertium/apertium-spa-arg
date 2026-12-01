# Trimmed lexical testvoc

Run `bash testvoc.sh` after building the pair and its monolingual dependencies.
The script can be invoked from any working directory. It requires the Apertium,
lttoolbox and CG tools used by the configured modes, Python 3.9+ and python3-lxml.

By default it reads modes from the pair's `modes/` directory and effective source
dictionaries from sibling monolingual repositories: `apertium-arg.arg.dix`,
`.deps/apertium-spa.spa.dix` and `.deps/apertium-cat.cat.dix`. Use effective DIX
files, not raw Spanish/Catalan metadix files. Override paths when needed:

```sh
bash testvoc.sh --modes /path/to/share/apertium/modes \
  --arg-dix /path/to/apertium-arg.arg.dix \
  --spa-dix /path/to/effective-source.dix --output /tmp/testvoc-results
```

The analyser from each mode is trimmed against its bidix again in a diagnostic
copy, inverted, and used to check membership of unique finite source readings.
Mandatory enclitic branches are removed from diagnostic XML copies before
expansion; regex-only entries and remaining enclitic readings are excluded.
Source dictionaries and installed models are never modified.

Each admitted reading is isolated with a sentence marker and NUL, then runs
through every mode stage from pretransfer onwards, including lexical selection,
transfer, posttransfer, generation preferences and postgeneration as applicable.
No unknown bilingual rows are filtered after the bidix. Source disambiguation
and tagging are skipped because inputs already specify individual readings.
AP_SETVAR is cleared: these summaries cover default preferences.

`testvoc-summary.*.txt` records per-POS totals, unknown translations (`@`) and
generation errors (`#`). PASS / Testvoc OK requires a nonempty inventory and zero
of both kinds of error. The process exits nonzero on inconsistencies or failed
commands. Errors, source/model hashes and commands are saved as JSON; intermediate
records are under the output directory's `tmp/`. Only reviewed summaries should
be committed. These numbers count lexical readings, not corpus coverage or lemmas.

This test does not certify semantic accuracy, contextual disambiguation, enclitic
combinations, regex-only entries or all generation-preference combinations.
Corpus and preference regression tests provide complementary evidence.

`inconsistency.sh` and `inconsistency-summary.sh` are historical helpers. They are
not used by this runner and their older raw-expansion pipeline and summaries
should not be used to certify current releases.
