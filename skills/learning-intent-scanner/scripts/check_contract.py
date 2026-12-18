#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

CONTRACT_HEADER_RE = re.compile(
    r"^(?:#+\s*)?LEARNING CONTRACT\s*\[([^\]]+)\]\s*$", re.MULTILINE
)
SUMMARY_HEADER_RE = re.compile(
    r"^(?:#+\s*)?Summary\s*\(STE\)\s*$", re.MULTILINE | re.IGNORECASE
)
REMAINING_RE = re.compile(
    r"^(?:[-*]\s*)?(?:\*\*)?Remaining 20% \(not STE100\):(?:\*\*)?\s*(.+)$",
    re.MULTILINE,
)
FIELD_LINE_RE = re.compile(r"^(?:[-*]\s*)?(?:\*\*)?([A-Za-z0-9 ()/%-]+?):(?:\*\*)?\s*(.+)$")
FENCE_RE = re.compile(r"^```.*?^```\s*$", re.MULTILINE | re.DOTALL)
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
WORD_TOKEN_RE = re.compile(r"[A-Za-z0-9_./:-]+")

REQUIRED_FIELDS = (
    "Target",
    "Source",
    "Depth",
    "Mastery Proof",
    "AI May Perform",
    "AI May Support",
    "Learner Must Perform",
    "Collaboration Role",
    "Information Verification",
    "Competence Verification",
    "Review After",
    "Remaining 20% (not STE100)",
)
IDENTIFIER_ONLY_FIELDS = {
    "Source",
    "Depth",
    "Collaboration Role",
    "Review After",
    "Remaining 20% (not STE100)",
}
PROCEDURAL_FIELDS = {"Mastery Proof", "Learner Must Perform"}
ALLOWED_DEPTHS = (
    "Orientation",
    "Understanding",
    "Application",
    "Independence",
    "Transfer",
)
ALLOWED_ROLES = ("Delegation", "Consultation", "Sparring")

PASSIVE_RE = re.compile(
    r"\b(?:is|are|was|were|be|been|being)\s+(?:not\s+|never\s+|always\s+|often\s+)?"
    r"(?:[a-z]+(?:ed|en|wn)|done|made|built|sent|kept|lost|found|run|set|put|cut|hit|"
    r"held|told|paid|taken|given|driven|written|broken|chosen|spoken|hidden|forgotten)\b",
    re.IGNORECASE,
)

FUNCTION_WORDS = {
    "a", "an", "the", "and", "or", "but", "nor", "so", "yet", "for", "of", "in",
    "on", "at", "to", "from", "by", "with", "without", "into", "onto", "upon",
    "across", "after", "before", "during", "through", "under", "over", "between",
    "within", "against", "about", "around", "as", "if", "when", "while", "where",
    "because", "until", "unless", "than", "that", "this", "these", "those", "which",
    "who", "whom", "whose", "what", "how", "why", "via", "per", "plus", "near",
    "like", "beyond", "despite", "toward", "towards", "is", "are", "was", "were",
    "be", "been", "being", "has", "have", "had", "do", "does", "did", "can",
    "could", "will", "would", "shall", "should", "may", "might", "must", "not",
    "no", "only", "each", "every", "all", "any", "some", "one", "two", "three",
    "four", "five", "i", "you", "we", "they", "it", "he", "she", "my", "your",
    "our", "their", "its", "cold", "solo", "raw", "new", "old", "full", "empty",
    "valid", "invalid", "active", "idle", "slow", "fast", "peak", "local",
    "remote", "live", "direct", "exact", "single", "first", "last", "next",
    "run", "runs", "read", "reads", "write", "writes", "check", "checks",
    "verify", "verifies", "drop", "drops", "send", "sends", "return", "returns",
    "close", "closes", "open", "opens", "build", "builds", "create", "creates",
    "update", "updates", "delete", "deletes", "parse", "parses", "load", "loads",
    "store", "stores", "query", "queries", "execute", "executes", "trigger",
    "triggers", "block", "blocks", "allow", "allows", "prove", "proves",
    "explain", "explains", "predict", "predicts", "isolate", "isolates",
    "author", "authors", "scaffold", "scaffolds", "trace", "traces", "select",
    "selects", "use", "uses", "call", "calls", "pass", "passes", "fail", "fails",
    "stop", "stops", "start", "starts", "hold", "holds", "set", "sets", "solve",
    "solves", "format", "formats", "extract", "extracts", "review", "reviews",
    "formulate", "formulates", "pick", "picks",
}

NON_NOUN_SUFFIXES = (
    "ly", "ed", "ing", "al", "ic", "ive", "ous", "able", "ible", "ful", "less",
)


def strip_fenced_blocks(text: str) -> str:
    return FENCE_RE.sub("", text)


def parse_exempted_terms(raw_value: str) -> set[str]:
    terms: set[str] = set()
    for chunk in re.split(r"[,;]", raw_value):
        cleaned = chunk.strip().strip("`'\"")
        if cleaned:
            terms.add(cleaned.lower())
            for sub in cleaned.split():
                terms.add(sub.strip("`'\"").lower())
    return terms


def parse_contract_fields(text: str) -> tuple[str | None, dict[str, str], list[str]]:
    cleaned = strip_fenced_blocks(text)
    violations: list[str] = []
    header_match = CONTRACT_HEADER_RE.search(cleaned)
    target_id = header_match.group(1).strip() if header_match else None
    if not target_id:
        violations.append("missing '# LEARNING CONTRACT [<target>]' header")

    fields: dict[str, str] = {}
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        rem_match = REMAINING_RE.match(line)
        if rem_match:
            fields["Remaining 20% (not STE100)"] = rem_match.group(1).strip()
            continue
        field_match = FIELD_LINE_RE.match(line)
        if field_match:
            key = field_match.group(1).strip()
            value = field_match.group(2).strip()
            if key in REQUIRED_FIELDS:
                fields[key] = value

    for req in REQUIRED_FIELDS:
        if not fields.get(req):
            violations.append(f"missing or empty required field: {req}")

    depth = fields.get("Depth", "")
    if depth and depth not in ALLOWED_DEPTHS:
        violations.append(
            f"invalid Depth '{depth}'; expected one of {', '.join(ALLOWED_DEPTHS)}"
        )

    role = fields.get("Collaboration Role", "")
    if role and role not in ALLOWED_ROLES:
        violations.append(
            f"invalid Collaboration Role '{role}'; expected one of {', '.join(ALLOWED_ROLES)}"
        )

    return target_id, fields, violations


def classify_sentence_kind(sentence: str, default_kind: str) -> str:
    stripped = sentence.strip()
    if stripped.endswith("?"):
        return "procedural"
    first_word = WORD_TOKEN_RE.findall(stripped.lower())
    if first_word and first_word[0] in {
        "run", "write", "execute", "predict", "isolate", "identify", "explain",
        "verify", "author", "trace", "build", "derive", "prove", "check", "select",
    }:
        return "procedural"
    return default_kind


def split_into_sentences(fragment: str, default_kind: str) -> list[tuple[str, str]]:
    results: list[tuple[str, str]] = []
    for part in SENTENCE_SPLIT_RE.split(fragment.strip()):
        piece = part.strip()
        if not piece:
            continue
        if len(WORD_TOKEN_RE.findall(piece)) < 2 and not piece.endswith("?"):
            continue
        kind = classify_sentence_kind(piece, default_kind)
        results.append((kind, piece))
    return results


def extract_prose_sentences(text: str) -> list[tuple[str, str]]:
    cleaned = strip_fenced_blocks(text)
    sentences: list[tuple[str, str]] = []
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if REMAINING_RE.match(line):
            continue
        field_match = FIELD_LINE_RE.match(line)
        if field_match:
            key = field_match.group(1).strip()
            value = field_match.group(2).strip()
            if key in IDENTIFIER_ONLY_FIELDS:
                continue
            default_kind = "procedural" if key in PROCEDURAL_FIELDS else "descriptive"
            sentences.extend(split_into_sentences(value, default_kind))
            continue
        unbulleted = re.sub(r"^(?:[-*]|\d+\.)\s+", "", line)
        sentences.extend(split_into_sentences(unbulleted, "descriptive"))
    return sentences


def is_passive_sentence(sentence: str) -> bool:
    without_code = re.sub(r"`[^`]+`", "TOKEN", sentence)
    return bool(PASSIVE_RE.search(without_code))


def has_excess_noun_cluster(
    sentence: str, exempted_terms: set[str] | None = None
) -> bool:
    exempt = exempted_terms or set()
    without_code = re.sub(r"`[^`]+`", " , ", sentence)
    segments = re.split(r"[,;:()\[\]/—–-]+", without_code)
    for segment in segments:
        run = 0
        for raw_tok in segment.split():
            tok = raw_tok.strip(".'\"?!").lower()
            if not tok or not tok.isalpha():
                run = 0
                continue
            if (
                tok in FUNCTION_WORDS
                or tok in exempt
                or tok.startswith("un")
                or (len(tok) > 4 and tok.endswith(NON_NOUN_SUFFIXES))
            ):
                run = 0
                continue
            run += 1
            if run >= 4:
                return True
    return False


def check_ste_compliance(
    sentences: list[tuple[str, str]],
    exempted_terms: set[str],
    max_proc: int,
    max_desc: int,
) -> dict:
    total = len(sentences)
    if total == 0:
        return {
            "total_sentences": 0,
            "compliant_sentences": 0,
            "ste_ratio": 0.0,
            "sentence_issues": ["document contains no evaluable prose sentences"],
        }

    compliant = 0
    issues: list[str] = []
    for kind, sentence in sentences:
        words = WORD_TOKEN_RE.findall(re.sub(r"`[^`]+`", "CODE", sentence))
        limit = max_proc if kind == "procedural" else max_desc
        reasons: list[str] = []
        if len(words) > limit:
            reasons.append(f"{kind} sentence has {len(words)} words (limit {limit})")
        if is_passive_sentence(sentence):
            reasons.append("passive voice construction detected")
        if has_excess_noun_cluster(sentence, exempted_terms):
            reasons.append("noun cluster exceeds 3 consecutive nouns")
        if reasons:
            issues.append(f"non-STE sentence ({'; '.join(reasons)}): {sentence}")
        else:
            compliant += 1

    ratio = round(compliant / total, 4)
    return {
        "total_sentences": total,
        "compliant_sentences": compliant,
        "ste_ratio": ratio,
        "sentence_issues": issues,
    }


def validate_document(
    text: str,
    summary_only: bool = False,
    max_proc: int = 20,
    max_desc: int = 25,
    min_ratio: float = 0.80,
) -> dict:
    cleaned = strip_fenced_blocks(text)
    violations: list[str] = []
    exempted_terms: set[str] = set()

    if summary_only:
        if not SUMMARY_HEADER_RE.search(cleaned):
            violations.append("missing 'Summary (STE)' header")
        rem_match = REMAINING_RE.search(cleaned)
        if not rem_match or not rem_match.group(1).strip():
            violations.append("missing or empty 'Remaining 20% (not STE100):' line")
        else:
            exempted_terms = parse_exempted_terms(rem_match.group(1))
    else:
        _, fields, contract_violations = parse_contract_fields(text)
        violations.extend(contract_violations)
        if "Remaining 20% (not STE100)" in fields:
            exempted_terms = parse_exempted_terms(fields["Remaining 20% (not STE100)"])

    sentences = extract_prose_sentences(text)
    ste = check_ste_compliance(sentences, exempted_terms, max_proc, max_desc)
    if ste["total_sentences"] == 0:
        violations.extend(ste["sentence_issues"])
    elif ste["ste_ratio"] < min_ratio:
        violations.append(
            f"STE100 compliance ratio {ste['ste_ratio']:.2f} is below required {min_ratio:.2f}"
        )
        violations.extend(ste["sentence_issues"])

    return {
        "valid": len(violations) == 0,
        "ste_ratio": ste["ste_ratio"],
        "total_sentences": ste["total_sentences"],
        "compliant_sentences": ste["compliant_sentences"],
        "sentence_issues": ste["sentence_issues"],
        "violations": violations,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate Learning Contract or Summary (STE) and 80% ASD-STE100 compliance."
    )
    parser.add_argument("--file", required=True, help="Path to markdown file or '-' for stdin")
    parser.add_argument("--summary-only", action="store_true")
    parser.add_argument("--max-procedural-words", type=int, default=20)
    parser.add_argument("--max-descriptive-words", type=int, default=25)
    parser.add_argument("--min-ste-ratio", type=float, default=0.80)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if args.file == "-":
        content = sys.stdin.read()
    else:
        path = Path(args.file)
        if not path.is_file():
            print(f"check_contract: file not found: {path}", file=sys.stderr)
            return 2
        content = path.read_text(encoding="utf-8")

    result = validate_document(
        content,
        summary_only=args.summary_only,
        max_proc=args.max_procedural_words,
        max_desc=args.max_descriptive_words,
        min_ratio=args.min_ste_ratio,
    )
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        if result["valid"]:
            print(
                f"VALID (STE100 {result['compliant_sentences']}/{result['total_sentences']} = "
                f"{result['ste_ratio']:.0%})"
            )
        else:
            for item in result["violations"]:
                print(f"VIOLATION: {item}", file=sys.stderr)
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
