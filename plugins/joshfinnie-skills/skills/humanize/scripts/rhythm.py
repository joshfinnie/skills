#!/usr/bin/env python3
"""Measure sentence-length rhythm in prose and flag flat stretches.

Usage:
    python3 rhythm.py FILE [FILE ...]
    cat draft.md | python3 rhythm.py

Prints each paragraph's sentence lengths in words and flags:
  - flat runs: 3+ consecutive sentences within a few words of each other
  - paragraphs of 4+ sentences with no short (<= 8 words) sentence
  - paragraphs of 4+ sentences with no long (>= 20 words) sentence
For sections with several paragraphs it repeats the checks across the whole
section (headings start a new one), since splitting prose into short
paragraphs can hide a flat stretch.

Pieces of 20+ sentences also get checks on the whole document: too many short
sentences, too few long ones, low variation overall, paragraphs that keep
ending on a short kicker, and runs of same-sized paragraphs.

Markdown frontmatter, fenced code, headings, tables, list items, HTML, and MDX
imports are skipped, since rhythm only applies to running prose. Links count as
their text and inline code as one word. Standard library only.

Exit code is 0 when clean, 1 when anything is flagged, 2 on a usage error.
"""

import re
import statistics
import sys

SHORT = 8
LONG = 20
RUN_MIN = 3
RUN_SPREAD = 4

DOC_MIN_SENTENCES = 20
SHORT_SHARE_MAX = 0.35
SWEEP = 25
SWEEP_SHARE_MIN = 0.08
VARIATION_MIN = 0.45
KICKER = 6
KICKER_SHARE_MAX = 0.30
KICKER_MIN_PARAGRAPHS = 4
SIZE_RUN = 4
SIZE_RATIO = 1.3
SIZE_MIN_WORDS = 20

ABBREVIATIONS = {
    "e.g", "i.e", "etc", "vs", "mr", "mrs", "ms", "dr", "prof", "sr", "jr",
    "st", "no", "fig", "approx", "inc", "ltd", "co", "u.s", "a.m", "p.m",
}

SENTENCE_END = re.compile(r"""([.!?]+)(["')\]*_]*)\s+(?=["'(\[*_`]*[A-Z0-9])""")
WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’.\-/]*")
LIST_ITEM = re.compile(r"^\s*([-*+]|\d+[.)])\s+")
MDX_MODULE = re.compile(r"""^(import\s+(["'{*]|\w+.*\sfrom\s)|export\s+(const|default|function|let|async)\b)""")


def clean_inline(text):
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return re.sub(r"`[^`]+`", "CODE", text)


def paragraphs(text):
    """Return (line number, text) per paragraph, with None at each heading."""
    lines = text.splitlines()
    first = 0
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                first = i + 1
                break

    blocks, current, start, fence, comment = [], [], 0, None, False

    def flush():
        if current:
            blocks.append((start, clean_inline(" ".join(current))))
            current.clear()

    for number, line in enumerate(lines[first:], first + 1):
        stripped = line.strip()
        if comment:
            comment = "-->" not in stripped
            continue
        marker = re.match(r"^(`{3,}|~{3,})", stripped)
        if fence:
            if marker and stripped.startswith(fence):
                fence = None
            continue
        if marker:
            flush()
            fence = marker.group(1)
            continue
        if stripped.startswith("<!--"):
            flush()
            comment = "-->" not in stripped
            continue
        skip = (
            not stripped
            or stripped.startswith(("#", "|", "<"))
            or LIST_ITEM.match(line)
            or MDX_MODULE.match(stripped)
            or re.fullmatch(r"[-*_]{3,}", stripped)
        )
        if skip:
            flush()
            if stripped.startswith("#"):
                blocks.append(None)
            continue
        if stripped.endswith(":") and len(stripped.split()) <= 5 and not current:
            continue
        if not current:
            start = number
        current.append(re.sub(r"^>\s?", "", stripped))
    flush()
    return blocks


def sentences(paragraph):
    parts, start = [], 0
    for match in SENTENCE_END.finditer(paragraph):
        before = paragraph[start:match.start()].split()
        last = before[-1].lower().rstrip(".") if before else ""
        if match.group(1) == "." and (last in ABBREVIATIONS or re.fullmatch(r"[a-z]", last)):
            continue
        parts.append(paragraph[start:match.end()].strip())
        start = match.end()
    tail = paragraph[start:].strip()
    if tail:
        parts.append(tail)
    return [p for p in parts if WORD.search(p)]


def word_count(sentence):
    return len(WORD.findall(sentence))


def flat_runs(lengths):
    runs, i = [], 0
    while i < len(lengths):
        j = i
        while j + 1 < len(lengths) and max(lengths[i:j + 2]) - min(lengths[i:j + 2]) <= RUN_SPREAD:
            j += 1
        if j - i + 1 >= RUN_MIN:
            runs.append((i, j))
            i = j + 1
        else:
            i += 1
    return runs


def clip(sentence, width=60):
    return sentence if len(sentence) <= width else sentence[: width - 3].rstrip() + "..."


def section_checks(every, owner):
    lengths = [n for _, n in every]
    notes = []
    for a, b in flat_runs(lengths):
        if owner[a] != owner[b]:
            notes.append(
                f"flat run across paragraphs ¶{owner[a]}-¶{owner[b]} ({min(lengths[a:b + 1])}-{max(lengths[a:b + 1])} words): "
                f'"{clip(every[a][0])}" ... "{clip(every[b][0])}"'
            )
    if len(lengths) >= 6 and min(lengths) > SHORT:
        notes.append(f"no short sentence (<= {SHORT} words) in this section")
    if len(lengths) >= 6 and max(lengths) < LONG:
        notes.append(f"no long sentence (>= {LONG} words) in this section")
    groups = " | ".join(" ".join(str(n) for (_, n), o in zip(every, owner) if o == p) for p in dict.fromkeys(owner))
    print(f"Section ¶{owner[0]}-¶{owner[-1]}: {groups}")
    for note in notes:
        print(f"  ! {note}")
    return bool(notes)


def document_checks(measured):
    lengths = [n for _, _, paragraph in measured for n in paragraph]
    if len(lengths) < DOC_MIN_SENTENCES:
        return False

    mean = statistics.mean(lengths)
    variation = statistics.pstdev(lengths) / mean
    short = sum(n <= SHORT for n in lengths) / len(lengths)
    sweeps = sum(n >= SWEEP for n in lengths) / len(lengths)
    print(
        f"Document: {len(measured)} paragraphs, {len(lengths)} sentences, mean {mean:.1f} words, "
        f"variation {variation:.2f}, short (<= {SHORT}) {short:.0%}, long (>= {SWEEP}) {sweeps:.0%}"
    )

    notes = []
    if short > SHORT_SHARE_MAX:
        notes.append(f"too choppy: {short:.1%} of sentences are {SHORT} words or fewer (keep it under {SHORT_SHARE_MAX:.0%})")
    if sweeps < SWEEP_SHARE_MIN:
        notes.append(f"few long sentences: {sweeps:.1%} run {SWEEP}+ words (aim for {SWEEP_SHARE_MIN:.0%} or more)")
    if variation < VARIATION_MIN:
        notes.append(f"low variation: {variation:.2f}, under {VARIATION_MIN}; lengths cluster around {mean:.0f} words")

    multi = [(line, paragraph) for _, line, paragraph in measured if len(paragraph) >= 3]
    kickers = [line for line, paragraph in multi if paragraph[-1] <= KICKER]
    if len(multi) >= KICKER_MIN_PARAGRAPHS and len(kickers) / len(multi) > KICKER_SHARE_MAX:
        notes.append(
            f"short kickers: {len(kickers)} of {len(multi)} paragraphs with 3+ sentences end on {KICKER} words or fewer "
            f"(lines {', '.join(map(str, kickers))})"
        )

    sizes = [sum(paragraph) for _, _, paragraph in measured]
    i = 0
    while i < len(sizes):
        j = i
        while j + 1 < len(sizes) and max(sizes[i:j + 2]) <= min(sizes[i:j + 2]) * SIZE_RATIO:
            j += 1
        if j - i + 1 >= SIZE_RUN and min(sizes[i:j + 1]) >= SIZE_MIN_WORDS:
            notes.append(
                f"same-sized paragraphs ¶{measured[i][0]}-¶{measured[j][0]} from line {measured[i][1]} "
                f"({', '.join(map(str, sizes[i:j + 1]))} words)"
            )
            i = j + 1
        else:
            i += 1

    for note in notes:
        print(f"  ! {note}")
    return bool(notes)


def report(text, label=None):
    flagged = 0
    total = 0
    measured = []
    every, owner = [], []
    if label:
        print(f"== {label}")
    number = 0
    for block in paragraphs(text) + [None]:
        if block is None:
            if len(set(owner)) > 1:
                flagged += section_checks(every, owner)
            every, owner = [], []
            continue
        line, paragraph = block
        number += 1
        sents = sentences(paragraph)
        if not sents:
            continue
        lengths = [word_count(s) for s in sents]
        every.extend(zip(sents, lengths))
        owner.extend([number] * len(sents))
        total += len(sents)
        measured.append((number, line, lengths))
        print(f"¶{number} L{line} ({len(sents)} sentence{'s' if len(sents) != 1 else ''}): {' '.join(map(str, lengths))}")
        notes = []
        for a, b in flat_runs(lengths):
            notes.append(
                f"flat run, sentences {a + 1}-{b + 1} ({min(lengths[a:b + 1])}-{max(lengths[a:b + 1])} words): "
                f'"{clip(sents[a])}" ... "{clip(sents[b])}"'
            )
        if len(sents) >= 4 and min(lengths) > SHORT:
            notes.append(f"no short sentence (<= {SHORT} words)")
        if len(sents) >= 4 and max(lengths) < LONG:
            notes.append(f"no long sentence (>= {LONG} words)")
        for note in notes:
            print(f"  ! {note}")
        flagged += bool(notes)
    if total == 0:
        print("No prose found.")
    else:
        flagged += document_checks(measured)
        print(f"{flagged} flag group{'s' if flagged != 1 else ''}, {total} sentences checked.")
    return flagged


def main(argv):
    if any(arg in ("-h", "--help") for arg in argv):
        print(__doc__.strip())
        return 0
    if not argv:
        if sys.stdin.isatty():
            print("Pass a file path or pipe text on stdin. See --help.", file=sys.stderr)
            return 2
        return 1 if report(sys.stdin.read()) else 0
    flagged = 0
    for index, path in enumerate(argv):
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError as error:
            print(f"Can't read {path}: {error.strerror}", file=sys.stderr)
            return 2
        if index:
            print()
        flagged += report(text, path if len(argv) > 1 else None)
    return 1 if flagged else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
