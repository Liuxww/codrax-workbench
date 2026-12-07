#!/usr/bin/env python3
"""Collect publicly visible product reviews with conservative access controls.

This collector deliberately does not log in, solve CAPTCHAs, use private APIs,
or bypass robots.txt/rate limits.  It saves one JSONL record per visible review
and a source-level status record so failed sources cannot be mistaken for data.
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
import urllib.robotparser
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable, Optional


USER_AGENT = "codrax-workbench-public-research/0.1"
PERFORMANCE_WORDS = re.compile(r"发热|发烫|卡顿|掉帧|耗电|掉电|闪退|死机|降频|帧率|不流畅")
DATE_PATTERN = re.compile(r"发表于[：:]?\s*(\d{4}[年/-]\d{1,2}[月/-]\d{1,2})")


@dataclass
class Review:
    source_platform: str
    source_url: str
    device_model: str
    collected_at: str
    raw_text: str
    published_at: Optional[str]
    performance_candidate: bool


class ZolReviewParser(HTMLParser):
    """Extract visible review text from ZOL's server-rendered review blocks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._comment_depth = 0
        self._words_depth = 0
        self._parts: list[str] = []
        self.reviews: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        classes = dict(attrs).get("class", "") or ""
        class_set = set(classes.split())
        if tag != "div":
            return
        if self._comment_depth:
            self._comment_depth += 1
        if self._words_depth:
            self._words_depth += 1
        if not self._comment_depth and "comments-item" in class_set:
            self._comment_depth += 1
            self._parts = []
        elif self._comment_depth and not self._words_depth and "words-article" in class_set:
            self._words_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag != "div":
            return
        if self._words_depth:
            self._words_depth -= 1
            if self._words_depth == 0:
                text = " ".join("".join(self._parts).split())
                if text:
                    self.reviews.append(unescape(text))
        if self._comment_depth:
            self._comment_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._words_depth:
            self._parts.append(data)


def robots_allowed(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    parser = urllib.robotparser.RobotFileParser()
    parser.set_url(robots_url)
    try:
        parser.read()
    except (urllib.error.URLError, OSError):
        # A missing or unavailable robots file is not consent to crawl.
        return False
    return parser.can_fetch(USER_AGENT, url)


def fetch(url: str, timeout: int) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, errors="replace")


def normalize_date(text: str) -> Optional[str]:
    match = DATE_PATTERN.search(text)
    if not match:
        return None
    return match.group(1).replace("年", "-").replace("月", "-").replace("日", "")


def collect_source(source: dict, timeout: int) -> tuple[list[Review], dict]:
    url = source["url"]
    status = {
        "type": "source_status",
        "source_platform": source["platform"],
        "source_url": url,
        "device_model": source["device_model"],
        "collected_at": datetime.now(timezone.utc).isoformat(),
    }
    if not robots_allowed(url):
        status.update({"status": "SKIPPED_ROBOTS_OR_UNAVAILABLE", "review_count": 0})
        return [], status
    try:
        html = fetch(url, timeout)
    except urllib.error.HTTPError as exc:
        status.update({"status": f"HTTP_{exc.code}", "review_count": 0})
        return [], status
    except urllib.error.URLError as exc:
        status.update({"status": "NETWORK_ERROR", "detail": str(exc.reason), "review_count": 0})
        return [], status

    parser = ZolReviewParser()
    parser.feed(html)
    now = datetime.now(timezone.utc).isoformat()
    reviews = [
        Review(
            source_platform=source["platform"],
            source_url=url,
            device_model=source["device_model"],
            collected_at=now,
            raw_text=text,
            published_at=normalize_date(text),
            performance_candidate=bool(PERFORMANCE_WORDS.search(text)),
        )
        for text in parser.reviews
    ]
    status.update({"status": "OK", "review_count": len(reviews)})
    return reviews, status


def load_sources(path: Path) -> Iterable[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("sources file must be a JSON list")
    for source in payload:
        if set(("platform", "url", "device_model")) - set(source):
            raise ValueError(f"invalid source: {source}")
        yield source


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--delay-seconds", type=float, default=5.0)
    parser.add_argument("--timeout", type=int, default=20)
    args = parser.parse_args()
    if args.delay_seconds < 2:
        parser.error("--delay-seconds must be at least 2 seconds")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    total = candidates = 0
    with args.output.open("w", encoding="utf-8") as output:
        for index, source in enumerate(load_sources(args.sources)):
            if index:
                time.sleep(args.delay_seconds)
            reviews, status = collect_source(source, args.timeout)
            for review in reviews:
                output.write(json.dumps(asdict(review), ensure_ascii=False) + "\n")
                total += 1
                candidates += review.performance_candidate
            output.write(json.dumps(status, ensure_ascii=False) + "\n")
    print(json.dumps({"reviews": total, "performance_candidates": candidates}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
