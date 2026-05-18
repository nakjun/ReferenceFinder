#!/usr/bin/env python3
"""Find citable papers from target venues and save categorized BibTeX Markdown.

This script reads journal/conference names from target_list.md, searches
Crossref for papers related to a user keyword or sentence, verifies DOI and
citation metadata, and writes accepted papers as copy-ready BibTeX blocks to
three Markdown files by publication year.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable


CROSSREF_WORKS_URL = "https://api.crossref.org/works"
OPENALEX_WORKS_URL = "https://api.openalex.org/works"
DOI_BIBTEX_URL = "https://doi.org/{doi}"
DEFAULT_TARGET_FILE = "target_list.md"
DEFAULT_OUTPUT_DIR_PREFIX = "search_result"
DEFAULT_USER_AGENT = "reference-bot/1.0 (mailto:your-email@example.com)"
ALLOWED_CROSSREF_TYPES = {"journal-article", "proceedings-article"}
BIBLE_MIN_CITATIONS = 500
CATEGORY_OUTPUTS = {
    "bible": ("search_result_bible.md", "Pre-2020 Bible Papers"),
    "recent": ("search_result_recent.md", "2020-2023 Recent Papers"),
    "sota": ("search_result_sota.md", "2024+ SOTA Papers"),
}


@dataclass
class Paper:
    title: str
    authors: list[str]
    year: int | None
    venue: str
    target_venue: str
    doi: str
    url: str
    citation_count: int
    source: str
    bibtex: str
    score: float


class ApiError(RuntimeError):
    pass


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def normalize_doi(value: str) -> str:
    value = value.strip()
    value = re.sub(r"^https?://(dx\.)?doi\.org/", "", value, flags=re.I)
    value = re.sub(r"^doi:\s*", "", value, flags=re.I)
    return value.strip().rstrip(".")


def normalize_name(value: str) -> str:
    value = value.casefold()
    value = re.sub(r"&", " and ", value)
    value = re.sub(r"[^a-z0-9]+", " ", value)
    stopwords = {
        "the",
        "and",
        "of",
        "on",
        "in",
        "for",
        "with",
        "international",
        "conference",
        "proceedings",
        "journal",
        "transactions",
        "symposium",
    }
    words = [word for word in value.split() if word not in stopwords]
    return " ".join(words)


def safe_path_part(value: str, max_length: int = 80) -> str:
    value = normalize_space(value)
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", value)
    value = re.sub(r"\s+", "_", value)
    value = re.sub(r"_+", "_", value).strip("._ ")
    if not value:
        return "query"
    return value[:max_length].rstrip("._ ")


def default_output_dir(query: str) -> str:
    return f"{DEFAULT_OUTPUT_DIR_PREFIX}_{safe_path_part(query)}"


def similarity(left: str, right: str) -> float:
    left_norm = normalize_name(left)
    right_norm = normalize_name(right)
    if not left_norm or not right_norm:
        return 0.0
    left_words = set(left_norm.split())
    right_words = set(right_norm.split())
    if left_words == right_words:
        return 1.0
    if len(left_words) <= 2 and left_words != right_words:
        return SequenceMatcher(None, left_norm, right_norm).ratio()
    if left_norm in right_norm or right_norm in left_norm:
        return 1.0
    return SequenceMatcher(None, left_norm, right_norm).ratio()


def read_target_venues(path: str) -> list[str]:
    venues: list[str] = []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line or line.startswith("#") or line.startswith("<!--"):
                    continue
                line = re.sub(r"^\s*[-*+]\s+", "", line)
                line = re.sub(r"^\s*\d+[.)]\s+", "", line)
                line = line.strip("` ")
                if line:
                    venues.append(line)
    except FileNotFoundError as exc:
        raise FileNotFoundError(
            f"Target venue file not found: {path}. Create it with one journal or conference per line."
        ) from exc
    return list(dict.fromkeys(venues))


def request_json(url: str, params: dict[str, Any], user_agent: str, timeout: int = 30) -> dict[str, Any]:
    query = urllib.parse.urlencode(params, doseq=True)
    request = urllib.request.Request(
        f"{url}?{query}",
        headers={
            "Accept": "application/json",
            "User-Agent": user_agent,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise ApiError(f"HTTP {exc.code} from {url}: {body[:300]}") from exc
    except urllib.error.URLError as exc:
        raise ApiError(f"Could not reach {url}: {exc}") from exc


def request_text(url: str, headers: dict[str, str], user_agent: str, timeout: int = 30) -> str:
    request_headers = {"User-Agent": user_agent}
    request_headers.update(headers)
    request = urllib.request.Request(url, headers=request_headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise ApiError(f"HTTP {exc.code} from {url}") from exc
    except urllib.error.URLError as exc:
        raise ApiError(f"Could not reach {url}: {exc}") from exc


def first_string(value: Any) -> str:
    if isinstance(value, list) and value:
        return str(value[0])
    if isinstance(value, str):
        return value
    return ""


def extract_year(item: dict[str, Any]) -> int | None:
    for key in ("published-print", "published-online", "published", "created", "issued"):
        parts = item.get(key, {}).get("date-parts")
        if parts and parts[0]:
            try:
                return int(parts[0][0])
            except (TypeError, ValueError):
                continue
    return None


def extract_authors(item: dict[str, Any]) -> list[str]:
    authors: list[str] = []
    for author in item.get("author", [])[:8]:
        given = author.get("given", "")
        family = author.get("family", "")
        name = normalize_space(f"{given} {family}")
        if name:
            authors.append(name)
    return authors


def crossref_candidates(
    query: str,
    venue: str,
    rows: int,
    user_agent: str,
) -> list[dict[str, Any]]:
    params = {
        "query.bibliographic": query,
        "query.container-title": venue,
        "rows": rows,
        "select": ",".join(
            [
                "DOI",
                "URL",
                "title",
                "author",
                "container-title",
                "published",
                "published-print",
                "published-online",
                "issued",
                "created",
                "is-referenced-by-count",
                "type",
                "score",
            ]
        ),
    }
    data = request_json(CROSSREF_WORKS_URL, params, user_agent)
    return data.get("message", {}).get("items", [])


def lookup_crossref_by_doi(doi: str, user_agent: str) -> dict[str, Any] | None:
    safe_doi = urllib.parse.quote(doi, safe="")
    try:
        data = request_json(f"{CROSSREF_WORKS_URL}/{safe_doi}", {}, user_agent)
    except ApiError:
        return None
    return data.get("message")


def lookup_openalex_by_doi(doi: str, user_agent: str) -> dict[str, Any] | None:
    params = {"filter": f"doi:{doi}", "per-page": 1}
    try:
        data = request_json(OPENALEX_WORKS_URL, params, user_agent)
    except ApiError:
        return None
    results = data.get("results", [])
    return results[0] if results else None


def doi_to_bibtex(doi: str, user_agent: str) -> str | None:
    url = DOI_BIBTEX_URL.format(doi=urllib.parse.quote(doi, safe="/"))
    try:
        bibtex = request_text(
            url,
            {"Accept": "application/x-bibtex; charset=utf-8"},
            user_agent,
        )
    except ApiError:
        return None
    bibtex = bibtex.strip()
    return bibtex if bibtex.startswith("@") else None


def fallback_bibtex(paper: Paper) -> str:
    key_bits = [paper.authors[0].split()[-1] if paper.authors else "paper"]
    if paper.year:
        key_bits.append(str(paper.year))
    key_bits.extend(re.findall(r"[A-Za-z0-9]+", paper.title)[:3])
    key = re.sub(r"[^A-Za-z0-9_:-]", "", "".join(key_bits)) or "paper"
    entry_type = "inproceedings" if "conference" in paper.venue.casefold() else "article"
    fields = {
        "title": paper.title,
        "author": " and ".join(paper.authors),
        "year": str(paper.year or ""),
        "journal": paper.venue if entry_type == "article" else "",
        "booktitle": paper.venue if entry_type == "inproceedings" else "",
        "doi": paper.doi,
        "url": paper.url,
    }
    body = "\n".join(f"  {name} = {{{value}}}," for name, value in fields.items() if value)
    return f"@{entry_type}{{{key},\n{body}\n}}"


def validate_and_build_paper(
    item: dict[str, Any],
    target_venue: str,
    min_citations: int,
    user_agent: str,
    delay_seconds: float,
) -> Paper | None:
    doi = normalize_doi(str(item.get("DOI", "")))
    if not doi:
        return None
    if item.get("type") not in ALLOWED_CROSSREF_TYPES:
        return None

    title = normalize_space(first_string(item.get("title")))
    venue = normalize_space(first_string(item.get("container-title")))
    if not title or not venue:
        return None
    venue_score = similarity(target_venue, venue)
    if venue_score < 0.72:
        return None

    time.sleep(delay_seconds)
    crossref_verified = lookup_crossref_by_doi(doi, user_agent)
    if not crossref_verified:
        return None
    if crossref_verified.get("type") not in ALLOWED_CROSSREF_TYPES:
        return None

    time.sleep(delay_seconds)
    openalex = lookup_openalex_by_doi(doi, user_agent)

    crossref_citations = int(crossref_verified.get("is-referenced-by-count") or 0)
    openalex_citations = int(openalex.get("cited_by_count") or 0) if openalex else 0
    citation_count = max(crossref_citations, openalex_citations)
    if citation_count < min_citations:
        return None

    verified_title = normalize_space(first_string(crossref_verified.get("title")) or title)
    verified_venue = normalize_space(first_string(crossref_verified.get("container-title")) or venue)
    if similarity(target_venue, verified_venue) < 0.72:
        return None

    url = crossref_verified.get("URL") or f"https://doi.org/{doi}"
    paper = Paper(
        title=verified_title,
        authors=extract_authors(crossref_verified),
        year=extract_year(crossref_verified),
        venue=verified_venue,
        target_venue=target_venue,
        doi=doi,
        url=url,
        citation_count=citation_count,
        source="Crossref + OpenAlex" if openalex else "Crossref",
        bibtex="",
        score=float(item.get("score") or 0.0),
    )

    time.sleep(delay_seconds)
    paper.bibtex = doi_to_bibtex(doi, user_agent) or fallback_bibtex(paper)
    return paper


def dedupe_papers(papers: Iterable[Paper]) -> list[Paper]:
    seen: set[str] = set()
    unique: list[Paper] = []
    for paper in papers:
        key = paper.doi.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(paper)
    return unique


def categorize_papers(papers: Iterable[Paper]) -> dict[str, list[Paper]]:
    categorized = {"bible": [], "recent": [], "sota": []}
    for paper in papers:
        if paper.year is None:
            continue
        if paper.year < 2020 and paper.citation_count >= BIBLE_MIN_CITATIONS:
            categorized["bible"].append(paper)
        elif paper.year < 2024:
            categorized["recent"].append(paper)
        else:
            categorized["sota"].append(paper)
    return categorized


def write_markdown(
    path: Path,
    title: str,
    query: str,
    venues: list[str],
    papers: list[Paper],
    category_note: str,
) -> None:
    lines = [
        f"# {title}",
        "",
        f"- Query: `{query}`",
        f"- Generated: {date.today().isoformat()}",
        f"- Target venues: {len(venues)}",
        f"- Verified papers: {len(papers)}",
        f"- Category: {category_note}",
        "",
    ]
    if not papers:
        lines.extend(
            [
                "No verified papers were found.",
                "",
                "Try a broader keyword, lower `--min-citations`, or check the spelling in `target_list.md`.",
                "",
            ]
        )
    for index, paper in enumerate(papers, start=1):
        authors = ", ".join(paper.authors[:4])
        if len(paper.authors) > 4:
            authors += ", et al."
        lines.extend(
            [
                f"## {index}. {paper.title}",
                "",
                f"- Venue: {paper.venue}",
                f"- Target matched: {paper.target_venue}",
                f"- Year: {paper.year or 'unknown'}",
                f"- Authors: {authors or 'unknown'}",
                f"- DOI: https://doi.org/{paper.doi}",
                f"- Citation count: {paper.citation_count}",
                f"- Verification: {paper.source}",
                "",
                "```bibtex",
                paper.bibtex.strip(),
                "```",
                "",
            ]
        )
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines))


def write_categorized_markdowns(
    output_dir: str,
    query: str,
    venues: list[str],
    papers: list[Paper],
    max_results_per_category: int,
) -> dict[str, int]:
    categorized = categorize_papers(papers)
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    notes = {
        "bible": "Published before 2020",
        "recent": "Published from 2020 through 2023",
        "sota": "Published in 2024 or later",
    }
    counts: dict[str, int] = {}
    for category, category_papers in categorized.items():
        filename, title = CATEGORY_OUTPUTS[category]
        category_papers = category_papers[:max_results_per_category]
        write_markdown(
            output_path / filename,
            title,
            query,
            venues,
            category_papers,
            notes[category],
        )
        counts[filename] = len(category_papers)
    return counts


def find_papers(args: argparse.Namespace) -> list[Paper]:
    venues = read_target_venues(args.targets)
    if not venues:
        raise ValueError(f"No target venues found in {args.targets}")

    papers: list[Paper] = []
    for venue in venues:
        print(f"[search] {venue}", file=sys.stderr)
        try:
            candidates = crossref_candidates(args.query, venue, args.rows, args.user_agent)
        except ApiError as exc:
            print(f"[warn] {venue}: {exc}", file=sys.stderr)
            continue
        accepted_for_venue = 0
        for item in candidates:
            if accepted_for_venue >= args.per_venue:
                break
            try:
                paper = validate_and_build_paper(
                    item,
                    venue,
                    args.min_citations,
                    args.user_agent,
                    args.delay,
                )
            except ApiError as exc:
                print(f"[warn] DOI validation failed: {exc}", file=sys.stderr)
                continue
            if paper:
                papers.append(paper)
                accepted_for_venue += 1
                print(
                    f"[ok] {paper.title} ({paper.citation_count} citations, {paper.doi})",
                    file=sys.stderr,
                )

    unique = dedupe_papers(papers)
    unique.sort(key=lambda paper: (paper.citation_count, paper.score), reverse=True)
    return unique


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Search target journals/conferences and save verified BibTeX results to Markdown."
    )
    parser.add_argument("query", help="Keyword or sentence to search for.")
    parser.add_argument("--targets", default=DEFAULT_TARGET_FILE, help="Markdown file containing target venues.")
    parser.add_argument(
        "--output-dir",
        help="Output directory. Default: ./search_result_{query}",
    )
    parser.add_argument("--rows", type=int, default=20, help="Crossref candidates to inspect per venue.")
    parser.add_argument("--per-venue", type=int, default=5, help="Maximum accepted papers per venue.")
    parser.add_argument("--max-results", type=int, default=50, help="Maximum papers written to each output file.")
    parser.add_argument("--min-citations", type=int, default=1, help="Minimum verified citation count.")
    parser.add_argument("--delay", type=float, default=0.2, help="Delay between API calls in seconds.")
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT, help="HTTP User-Agent for scholarly APIs.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.output_dir:
        args.output_dir = default_output_dir(args.query)
    try:
        venues = read_target_venues(args.targets)
        papers = find_papers(args)
        counts = write_categorized_markdowns(
            args.output_dir,
            args.query,
            venues,
            papers,
            args.max_results,
        )
    except (ApiError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for filename, count in counts.items():
        print(f"Wrote {count} verified papers to {Path(args.output_dir) / filename}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
