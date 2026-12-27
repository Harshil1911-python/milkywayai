"""AST-aware code chunking for meaningful units without an LLM.

Inspired by supermemoryai/code-chunk (https://github.com/supermemoryai/code-chunk):
split at semantic boundaries (functions, classes, methods) rather than arbitrary
character limits, and attach light scope/signature context for embeddings.
"""
from __future__ import annotations

import ast
import re
from typing import Dict, List, Optional, Tuple

LANG_BY_EXT = {
    ".py": "python", ".pyi": "python",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".go": "go", ".rs": "rust", ".java": "java",
    ".c": "c", ".h": "c", ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".hpp": "cpp",
    ".cs": "csharp", ".rb": "ruby", ".php": "php", ".swift": "swift",
    ".kt": "kotlin", ".kts": "kotlin", ".scala": "scala",
    ".sh": "shell", ".bash": "shell", ".zsh": "shell",
    ".sql": "sql", ".r": "r", ".lua": "lua", ".dart": "dart",
}


def detect_language(filepath: str) -> Optional[str]:
    name = (filepath or "").lower()
    for ext, lang in LANG_BY_EXT.items():
        if name.endswith(ext):
            return lang
    return None


def _line_slice(lines: List[str], start: int, end: int) -> str:
    start = max(1, start)
    end = min(len(lines), end)
    if end < start:
        return ""
    return "\n".join(lines[start - 1 : end])


def _python_entities(source: str) -> List[Dict]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    lines = source.splitlines()
    entities: List[Dict] = []

    def walk(node: ast.AST, scope: List[str]):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = getattr(child, "name", "") or ""
                start = getattr(child, "lineno", 1) or 1
                end = getattr(child, "end_lineno", start) or start
                if getattr(child, "decorator_list", None):
                    for dec in child.decorator_list:
                        dline = getattr(dec, "lineno", start) or start
                        if dline < start:
                            start = dline
                kind = "class" if isinstance(child, ast.ClassDef) else "function"
                if isinstance(child, ast.AsyncFunctionDef):
                    kind = "async_function"
                first = lines[start - 1].strip() if 0 < start <= len(lines) else name
                entities.append({
                    "name": name, "type": kind, "start": start, "end": end,
                    "scope": list(scope), "signature": first[:200],
                    "text": _line_slice(lines, start, end),
                })
                walk(child, scope + [name])
            elif isinstance(child, (ast.Module, ast.If, ast.Try, ast.With, ast.For, ast.While)):
                walk(child, scope)

    walk(tree, [])
    return entities


def _heuristic_entities(source: str, language: str) -> List[Dict]:
    lines = source.splitlines()
    entities: List[Dict] = []
    patterns: List[Tuple[str, str]] = []
    if language in ("javascript", "typescript"):
        patterns = [
            (r"^\s*(export\s+)?(async\s+)?function\s+(\w+)", "function"),
            (r"^\s*(export\s+)?(default\s+)?class\s+(\w+)", "class"),
            (r"^\s*(export\s+)?(const|let|var)\s+(\w+)\s*=\s*(async\s*)?\(", "function"),
            (r"^\s*(export\s+)?(const|let|var)\s+(\w+)\s*=\s*(async\s*)?\([^)]*\)\s*=>", "function"),
        ]
    elif language == "go":
        patterns = [
            (r"^\s*func\s+(\([^)]+\)\s+)?(\w+)\s*\(", "function"),
            (r"^\s*type\s+(\w+)\s+(struct|interface)\b", "type"),
        ]
    elif language == "rust":
        patterns = [
            (r"^\s*(pub(\([^)]*\))?\s+)?(async\s+)?fn\s+(\w+)", "function"),
            (r"^\s*(pub(\([^)]*\))?\s+)?(struct|enum|trait|impl)\s+(\w+)", "type"),
        ]
    elif language == "java":
        patterns = [
            (r"^\s*(public|private|protected)?\s*(static\s+)?(class|interface|enum)\s+(\w+)", "class"),
            (r"^\s*(public|private|protected)?\s*(static\s+)?[\w<>\[\]]+\s+(\w+)\s*\([^;]*\)\s*\{", "method"),
        ]
    elif language in ("c", "cpp", "csharp"):
        patterns = [
            (r"^\s*(public|private|protected)?\s*(static\s+)?(class|struct|interface)\s+(\w+)", "class"),
            (r"^\s*[\w:<>\*&]+\s+(\w+)\s*\([^;]*\)\s*\{", "function"),
        ]
    else:
        patterns = [
            (r"^\s*(def|function|func|fn|sub|proc)\s+(\w+)", "function"),
            (r"^\s*(class|struct|interface|type)\s+(\w+)", "class"),
        ]
    compiled = [(re.compile(p), kind) for p, kind in patterns]
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        matched = None
        for cre, kind in compiled:
            m = cre.match(line)
            if m:
                name = m.group(m.lastindex) if m.lastindex else f"entity_{i+1}"
                matched = (kind, name)
                break
        if not matched:
            i += 1
            continue
        kind, name = matched
        start = i + 1
        depth, saw_open, end = 0, False, start
        for j in range(i, n):
            for ch in lines[j]:
                if ch == "{":
                    depth += 1; saw_open = True
                elif ch == "}":
                    depth -= 1
            end = j + 1
            if saw_open and depth <= 0:
                break
            if not saw_open and j > i and j + 1 < n:
                nxt = lines[j + 1]
                if any(cre.match(nxt) for cre, _ in compiled):
                    break
        text = "\n".join(lines[start - 1 : end])
        entities.append({
            "name": name, "type": kind, "start": start, "end": end,
            "scope": [], "signature": line.strip()[:200], "text": text,
        })
        i = end if end > i else i + 1
    return entities


def _format_chunk(filepath: str, entity: Dict, max_chars: int = 4000) -> str:
    scope = entity.get("scope") or []
    scope_str = " > ".join(scope + [entity.get("name") or ""]) if scope else (entity.get("name") or "")
    header_lines = [
        f"# {filepath}",
        f"# Scope: {scope_str}" if scope_str else None,
        f"# Defines: {entity.get('signature') or entity.get('name') or ''}",
        f"# Lines: {entity.get('start')}-{entity.get('end')}",
    ]
    header = "\n".join(h for h in header_lines if h)
    body = (entity.get("text") or "").strip()
    if len(body) > max_chars:
        body = body[: max_chars - 20] + "\n# ... truncated"
    return f"{header}\n\n{body}".strip()


def _pack_remainder(filepath: str, source: str, covered: set, max_chars: int = 2500) -> List[str]:
    lines = source.splitlines()
    packs: List[str] = []
    buf: List[str] = []
    buf_start = 1
    for i, line in enumerate(lines, start=1):
        if i in covered:
            if buf:
                text = "\n".join(buf).strip()
                if text and len(text) > 20:
                    packs.append(f"# {filepath}\n# Scope: module\n# Lines: {buf_start}-{i-1}\n\n{text}")
                buf = []
            continue
        if not buf:
            buf_start = i
        buf.append(line)
        if sum(len(x) + 1 for x in buf) >= max_chars:
            text = "\n".join(buf).strip()
            if text:
                packs.append(f"# {filepath}\n# Scope: module\n# Lines: {buf_start}-{i}\n\n{text}")
            buf = []
    if buf:
        text = "\n".join(buf).strip()
        if text and len(text) > 20:
            packs.append(f"# {filepath}\n# Scope: module\n# Lines: {buf_start}-{len(lines)}\n\n{text}")
    return packs


def chunk_code(filepath: str, source: str, *, max_chunk_size: int = 4000) -> List[str]:
    source = (source or "").replace("\r\n", "\n").replace("\r", "\n")
    if not source.strip():
        return []
    filepath = filepath or "code.txt"
    language = detect_language(filepath) or "text"
    entities: List[Dict] = []
    if language == "python":
        entities = _python_entities(source)
    if not entities:
        entities = _heuristic_entities(source, language)
    entities = sorted(entities, key=lambda e: (e["start"], -(e["end"] - e["start"])))
    selected: List[Dict] = []
    covered_ranges: List[Tuple[int, int]] = []
    for ent in entities:
        s, e = ent["start"], ent["end"]
        nested = any(cs <= s and e <= ce for cs, ce in covered_ranges)
        if nested and ent.get("scope"):
            selected.append(ent)
            continue
        if nested:
            continue
        selected.append(ent)
        covered_ranges.append((s, e))
    chunks: List[str] = []
    covered_lines: set = set()
    for ent in selected:
        for ln in range(ent["start"], ent["end"] + 1):
            covered_lines.add(ln)
        text = ent.get("text") or ""
        if len(text) > max_chunk_size * 1.5:
            parts = re.split(r"\n\s*\n", text)
            buf = ""
            for p in parts:
                if not buf:
                    buf = p
                elif len(buf) + 2 + len(p) <= max_chunk_size:
                    buf = buf + "\n\n" + p
                else:
                    ent2 = dict(ent); ent2["text"] = buf
                    chunks.append(_format_chunk(filepath, ent2, max_chunk_size))
                    buf = p
            if buf:
                ent2 = dict(ent); ent2["text"] = buf
                chunks.append(_format_chunk(filepath, ent2, max_chunk_size))
        else:
            chunks.append(_format_chunk(filepath, ent, max_chunk_size))
    for pack in _pack_remainder(filepath, source, covered_lines, max_chars=max_chunk_size):
        if "import" in pack[:240] or "from " in pack[:240]:
            chunks.insert(0, pack)
        else:
            chunks.append(pack)
    seen = set()
    out: List[str] = []
    for c in chunks:
        key = re.sub(r"\s+", " ", c).strip()[:300]
        if key in seen:
            continue
        seen.add(key)
        if len(c.strip()) >= 15:
            out.append(c.strip())
    if not out and source.strip():
        lines = source.splitlines()
        size = 80
        for i in range(0, len(lines), size):
            block = "\n".join(lines[i : i + size]).strip()
            if block:
                out.append(f"# {filepath}\n# Lines: {i+1}-{min(i+size, len(lines))}\n\n{block}")
    return out


def is_code_filename(filename: str) -> bool:
    return detect_language(filename or "") is not None
