# Reference Bot

`reference_finder.py` searches papers related to a keyword or sentence from
journals/conferences listed in `target_list.md`, verifies DOI and citation
metadata, and saves copy-ready BibTeX entries into three categorized Markdown
files.

## Usage

Edit `target_list.md` first, then run:

```powershell
python reference_finder.py "retrieval augmented generation"
```

Useful options:

```powershell
python reference_finder.py "large language model evaluation" --min-citations 10 --per-venue 3 --max-results 20
```

The script uses Crossref to search and verify DOI metadata, then checks
OpenAlex citation counts when available. Results with missing DOI, mismatched
venue names, or citation counts below `--min-citations` are excluded.

## Output Files

- `search_result_bible.md`: papers published before 2020
- `search_result_recent.md`: papers published from 2020 through 2023
- `search_result_sota.md`: papers published in 2024 or later

Use `--output-dir` to write these files to another directory:

```powershell
python reference_finder.py "diffusion models" --output-dir results
```

`--max-results` limits the number of papers per output file, not the combined
total across all categories.
