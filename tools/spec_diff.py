"""What changed in Discord's OpenAPI spec between two commits, for Murmur.

    python3 -I tools/spec_diff.py PINNED_SHA LATEST_SHA spec/USED > body.md

Fetches specs/openapi.json at both commits of github.com/discord/discord-api-spec
and writes, as Markdown: the API version, each operation and schema that
spec/USED lists and that changed (properties added, removed or retyped;
required fields; enum values), and a count of everything else that moved.
The spec-watch workflow posts it as an issue. Standard library only.
"""

import json
import re
import sys
import urllib.request

SPEC = "https://raw.githubusercontent.com/discord/discord-api-spec/{sha}/specs/openapi.json"
REPO = "https://github.com/discord/discord-api-spec"
LIMIT = 60000  # an issue's body holds 65536 characters


def fetch(sha):
    with urllib.request.urlopen(SPEC.format(sha=sha), timeout=60) as r:
        return json.load(r)


def used(path):
    ops, schemas = [], []
    with open(path, encoding="utf-8") as f:
        for line in f:
            words = line.split()
            if len(words) == 3 and words[0] == "op":
                ops.append((words[1].lower(), words[2]))
            elif len(words) == 2 and words[0] == "schema":
                schemas.append(words[1])
    return ops, schemas


def canon(x):
    return json.dumps(x, sort_keys=True)


def code(text):
    """`text` as an inline code span, whatever is in it: the spec is
    Discord's, and nothing in it may become Markdown, a link or a mention.

    Line breaks become spaces; each @ is followed by a zero-width joiner, so
    that no @name pings anyone; and the fence is one backtick longer than the
    longest run of backticks inside, padded with spaces where the text starts
    or ends with one."""
    t = " ".join(str(text).split())[:200]
    t = t.replace("@", "@\u200d")
    longest, run = 0, 0
    for ch in t:
        run = run + 1 if ch == "`" else 0
        longest = max(longest, run)
    fence = "`" * (longest + 1)
    pad = " " if t.startswith("`") or t.endswith("`") or t == "" else ""
    return f"{fence}{pad}{t}{pad}{fence}"


def describe(x):
    """A property's type, briefly: its $ref, its type, or its alternatives."""
    if not isinstance(x, dict):
        return canon(x)
    if "$ref" in x:
        return x["$ref"].split("/")[-1]
    for k in ("oneOf", "anyOf", "allOf"):
        if k in x:
            return " | ".join(describe(y) for y in x[k])
    t = x.get("type")
    if isinstance(t, list):
        t = " | ".join(str(y) for y in t)
    if t == "array":
        return "array of " + describe(x.get("items", {}))
    if "const" in x:
        return "const " + canon(x["const"])
    return str(t) if t else canon(x)[:80]


def schema_changes(old, new):
    out = []
    op, np = old.get("properties", {}), new.get("properties", {})
    for k in sorted(set(np) - set(op)):
        out.append(f"- added {code(k)}: {code(describe(np[k]))}")
    for k in sorted(set(op) - set(np)):
        out.append(f"- **removed** {code(k)}")
    for k in sorted(set(op) & set(np)):
        if canon(op[k]) != canon(np[k]):
            a, b = describe(op[k]), describe(np[k])
            out.append(f"- changed {code(k)}: {code(a)} → {code(b)}" if a != b else f"- changed {code(k)} (details)")
    oreq, nreq = set(old.get("required", [])), set(new.get("required", []))
    for k in sorted(nreq - oreq):
        out.append(f"- {code(k)} is now **required**")
    for k in sorted(oreq - nreq):
        out.append(f"- {code(k)} is no longer required")
    oe = [canon(x.get("const")) for x in old.get("oneOf", []) if isinstance(x, dict) and "const" in x]
    ne = [canon(x.get("const")) for x in new.get("oneOf", []) if isinstance(x, dict) and "const" in x]
    for v in ne:
        if v not in oe:
            out.append(f"- new value {code(v)}")
    for v in oe:
        if v not in ne:
            out.append(f"- **value {code(v)} removed**")
    if not out and canon(old) != canon(new):
        out.append("- changed in its details (descriptions, formats or constraints)")
    return out


def op_changes(old, new):
    out = []
    for part in ("parameters", "requestBody", "responses", "deprecated", "security"):
        if canon(old.get(part)) != canon(new.get(part)):
            out.append(f"- its {code(part)} changed")
    if not out and canon(old) != canon(new):
        out.append("- changed in its details (descriptions or examples)")
    return out


def main(pinned, latest, used_path):
    for sha in (pinned, latest):
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            sys.exit(f"not a commit: {sha!r}")
    old, new = fetch(pinned), fetch(latest)
    ops, schemas = used(used_path)
    lines = [
        f"Discord's API spec has moved from the pinned [`{pinned[:12]}`]({REPO}/commit/{pinned})"
        f" to [`{latest[:12]}`]({REPO}/commit/{latest})"
        f" ([compare]({REPO}/compare/{pinned}...{latest})).",
        "",
    ]
    ov, nv = old.get("info", {}).get("version"), new.get("info", {}).get("version")
    if ov != nv:
        lines += [f"**The API version changed: {code(ov)} → {code(nv)}.**", ""]

    touched = []
    for method, path in ops:
        a = old.get("paths", {}).get(path, {}).get(method)
        b = new.get("paths", {}).get(path, {}).get(method)
        if a is None and b is None:
            touched.append((code(f"{method.upper()} {path}"), ["- in neither spec: is spec/USED right?"]))
        elif b is None:
            touched.append((code(f"{method.upper()} {path}"), ["- **removed**"]))
        elif a is None:
            touched.append((code(f"{method.upper()} {path}"), ["- added"]))
        else:
            c = op_changes(a, b)
            if c:
                touched.append((code(f"{method.upper()} {path}"), c))
    osch, nsch = old.get("components", {}).get("schemas", {}), new.get("components", {}).get("schemas", {})
    for name in schemas:
        a, b = osch.get(name), nsch.get(name)
        if a is None and b is None:
            touched.append(("schema " + code(name), ["- in neither spec: is spec/USED right?"]))
        elif b is None:
            touched.append(("schema " + code(name), ["- **removed**"]))
        elif a is None:
            touched.append(("schema " + code(name), ["- added"]))
        else:
            c = schema_changes(a, b)
            if c:
                touched.append(("schema " + code(name), c))

    lines.append("## What Murmur uses")
    lines.append("")
    if touched:
        for title, changes in touched:
            lines.append(f"### {title}")
            lines += changes
            lines.append("")
    else:
        lines += ["Nothing that Murmur calls or reads changed.", ""]

    opaths, npaths = set(old.get("paths", {})), set(new.get("paths", {}))
    added, removed = sorted(npaths - opaths), sorted(opaths - npaths)
    changed_paths = sorted(p for p in opaths & npaths if canon(old["paths"][p]) != canon(new["paths"][p]))
    sadded, sremoved = sorted(set(nsch) - set(osch)), sorted(set(osch) - set(nsch))
    schanged = sorted(n for n in set(osch) & set(nsch) if canon(osch[n]) != canon(nsch[n]))
    lines += [
        "## Everything else",
        "",
        f"- paths: {len(added)} added, {len(removed)} removed, {len(changed_paths)} changed",
        f"- schemas: {len(sadded)} added, {len(sremoved)} removed, {len(schanged)} changed",
        "",
    ]
    for title, items in (("New paths", added), ("Removed paths", removed), ("New schemas", sadded)):
        if items:
            shown = ", ".join(code(x) for x in items[:40])
            more = f" and {len(items) - 40} more" if len(items) > 40 else ""
            lines += [f"{title}: {shown}{more}", ""]
    lines += [
        "---",
        "When this has been looked at, and Murmur changed where it had to be, move",
        f"`spec/PINNED` to `{latest}`; this issue is then left alone until the spec moves again.",
        "",
        "_Written by the spec-watch workflow._",
    ]
    body = "\n".join(lines)
    if len(body) > LIMIT:
        # Cut at a line's end, so that no code span is left open.
        cut = body.rfind("\n", 0, LIMIT)
        body = body[:cut if cut > 0 else 0] + "\n\n…(cut short: see the compare link)\n"
    sys.stdout.write(body)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("usage: spec_diff.py PINNED_SHA LATEST_SHA USED_FILE")
    main(sys.argv[1], sys.argv[2], sys.argv[3])
