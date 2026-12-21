#!/usr/bin/env python3
"""Default-deny of floating point in the trees listed in TREES.

Every float type, literal, float-producing parser call and float math function in
those trees is a finding, whatever the path is called. Exceptions live in
float_allowlist.json.

Comments are ignored in every language. String contents are ignored in C++, Go,
proto and Python. A file type with no scanner is itself a finding, so nothing goes
unchecked silently.

Known limits. SQL embedded in Go or C++ strings is not scanned; neither is Go's
encoding/json decoding numbers into `any`, which yields float64 (decode into
typed structs or use json.Number). The same goes for Python's json module, which
returns float for 1.5 unless given parse_float, and for Python's time.time() and
negative powers. In shell scripts only commands that calculate with fractions are
found, not programs embedded in strings. YAML 1.1 reads 1e3 as text, so that form
passes in YAML. cmake/, deploy/ and manifests/ are not scanned: they hold build,
service and program management files, not booked values.
"""
import argparse
import ast
import json
import os
import re
import sys
from collections import Counter, namedtuple
from itertools import chain

import yaml

TREES = ("cpp", "go", "contracts", "db", "config", "tests", "tools", "sdk")
IGNORED_FOLDERS = {"__pycache__"}
# Pinned package lists hold versions such as 6.0.3 and nothing else.
REQUIREMENTS = re.compile(r"requirements[\w-]*\.txt")
IGNORED_NAMES = {".gitkeep", ".DS_Store", "CMakeLists.txt", "LICENSE"}
IGNORED_EXTENSIONS = {".md"}
# Booked values live here, so no exception can be reviewed in. Matched against the
# path and against the reported expression.
NEVER_ALLOWLIST = re.compile(
    r"money|price|qty|quantit|fee|margin|settle|cash|ledger|fixed_?point|posttrade|portfolio|notional|amount|balance|tick", re.I
)

# Samples that exist to prove floats are rejected. For these the check is
# inverted: a float is required. The manifest must also list the file as rejected
# by the lexical layer. It cannot drive this alone, because it gives the same
# layer to samples about null and duplicate keys, which hold no float.
SAMPLES = "contracts/events/samples/"
FLOAT_SAMPLES = (
    "invalid.exponent-quantity.json",
    "invalid.float-price-integral.json",
    "invalid.float-price.json",
)

Finding = namedtuple("Finding", "path line token")

# --- C++, Go and proto -------------------------------------------------------

_BLOCK = r"/\*.*?(?:\*/|\Z)"
_LINE = r"//[^\n]*"
_DQ = r'"(?:\\.|[^"\\\n])*"'
_SQ = r"'(?:\\.|[^'\\\n])*'"
_NUMBER = r"\.?\d(?:[eEpP][+-]|'(?=[0-9A-Za-z])|[\w.])*"
_WORD = r"[A-Za-z_]\w*"


def _lexer(*strings):
    skip = "|".join((_LINE, _BLOCK) + strings)
    return re.compile(r"(?P<skip>%s)|(?P<num>%s)|(?P<word>%s)" % (skip, _NUMBER, _WORD), re.S)


LEX_CPP = _lexer(r'(?:u8|[uUL])?R"(?P<delim>[^ ()\\\t\n]*)\(.*?\)(?P=delim)"', _DQ, _SQ)
LEX_GO = _lexer(r"`[^`]*`", _DQ, _SQ)
LEX_PROTO = _lexer(_DQ, _SQ)

CPP_WORD = re.compile(
    r"float|double|(?:b?float\d+|float|double)_t|_Float\d+x?|__float\d+|__fp16|_Decimal\d+"
    r"|sto[fd]|stold|strto[fd]|strtold|w?atof"
)
GO_WORD = re.compile(r"float(?:32|64)|complex(?:64|128)|ParseFloat|NewFloat|Float(?:32|64)?")
# Struct and Value carry every number as a double.
PROTO_WORD = re.compile(r"float|double|FloatValue|DoubleValue|Struct|ListValue|Value")
FLOAT_LITERAL = re.compile(r"\.\d|\d[\d'_]*(?:\.|[eE][+-]?\d)|0[xX][\da-fA-F'_]*(?:\.[\da-fA-F'_]*)?[pP]")


# Functions whose result is a double even when every argument is an integer.
_MATH = (
    r"(?:a?(?:sin|cos|tan)h?|atan2|sqrt|cbrt|pow|exp|exp2|expm1|log|log2|log10|log1p|logb|ilogb|floor|ceil|trunc|round|lround"
    r"|llround|rint|lrint|llrint|nearbyint|fmod|remainder|remquo|modf|hypot|lerp|fabs|fma|fmax|fmin|fdim|ldexp|frexp|scalbn"
    r"|scalbln|copysign|nextafter|erfc?|tgamma|lgamma|difftime)[fl]?"
)
CPP_PATTERNS = (
    re.compile(r"\bstd\s*::\s*%s\b" % _MATH),
    re.compile(r"(?<![\w.])(?:__builtin_)?%s(?=\s*\()" % _MATH),
    re.compile(r"#\s*include\s*<\s*(?:cmath|math\.h|tgmath\.h|numbers|complex|complex\.h|cfloat|float\.h)\s*>"),
    re.compile(r"\bstd\s*::\s*numbers\b"),
    re.compile(r"\b(?:uniform_real|normal|lognormal|exponential|gamma|weibull|cauchy|chi_squared|student_t|fisher_f)_distribution\b"
               r"|\bgenerate_canonical\b"),
)
GO_PATTERNS = (
    # Only the integer limits of package math are integers.
    re.compile(r"(?<![\w.])math\s*\.\s*(?!(?:MaxInt|MinInt|MaxUint)(?:8|16|32|64)?\b)\w+"),
    # time.Duration methods that return float64.
    re.compile(r"\.\s*(?:Seconds|Minutes|Hours)(?=\s*\()"),
    re.compile(r"\b(?:FormatFloat|AppendFloat|SetFloat64|NormFloat64|ExpFloat64)\b"),
)
# Strings are kept for this one: an import path is a string.
GO_IMPORT = re.compile(r'[\w.]+[ \t]+"math"|"math/cmplx"')


def blank(match):
    return re.sub(r"[^\n]", " ", match.group())


def scan_patterns(text, lexer, patterns, imports=None):
    """Find calls that the word lexer cannot judge one token at a time."""
    code = lexer.sub(lambda m: blank(m) if m.group("skip") else m.group(), text)
    for pattern in patterns:
        for match in pattern.finditer(code):
            yield code.count("\n", 0, match.start()) + 1, " ".join(match.group().split())
    if imports:
        commentless = lexer.sub(lambda m: blank(m) if (m.group("skip") or "").startswith(("//", "/*")) else m.group(), text)
        for match in imports.finditer(commentless):
            token = " ".join(match.group().split())
            if token != 'import "math"':
                yield commentless.count("\n", 0, match.start()) + 1, token


def scan_code(text, lexer, words, imaginary=False):
    for match in lexer.finditer(text):
        token = match.group("num") or match.group("word")
        if token is None:
            continue
        if match.group("num"):
            bad = FLOAT_LITERAL.match(token) or (imaginary and re.fullmatch(r"[\d_]+i", token))
        else:
            bad = words.fullmatch(token)
        if bad:
            yield text.count("\n", 0, match.start()) + 1, token


# --- Python ------------------------------------------------------------------

# Modules whose ordinary results are floats or rounded decimals.
PYTHON_MODULES = {"random", "numpy", "decimal", "math", "cmath", "statistics"}
# Methods of random.Random that return a float. The others return integers or
# members of a list, so an exception for the import does not cover these.
RANDOM_FLOATS = {"random", "uniform", "triangular", "gauss", "normalvariate", "lognormvariate", "expovariate", "betavariate",
                 "gammavariate", "vonmisesvariate", "paretovariate", "weibullvariate"}


def is_path(node):
    """True if `left / node` or `node / right` can only be pathlib.

    Dividing a number by text is an error in Python, and a path divided by
    anything is a path.
    """
    if isinstance(node, ast.JoinedStr) or (isinstance(node, ast.Constant) and isinstance(node.value, str)):
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("str", "Path"):
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Div)):
        return is_path(node.left) or is_path(node.right)
    return False


def scan_python(text):
    tree = ast.parse(text)
    # `isinstance(x, float)` is how a script rejects floats.
    checked = {
        id(name)
        for call in ast.walk(tree)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id in ("isinstance", "issubclass")
        for argument in call.args[1:]
        for name in ast.walk(argument)
    }
    # Local names of the modules above, so that each use is reported, not only the import.
    modules, aliases = set(), {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in PYTHON_MODULES:
                    modules.add(alias.name.split(".")[0])
                    aliases[alias.asname or alias.name.split(".")[0]] = alias.name
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in PYTHON_MODULES:
            modules.add(node.module.split(".")[0])
    for node in ast.walk(tree):
        token = None
        if isinstance(node, ast.Constant) and isinstance(node.value, (float, complex)):
            token = repr(node.value)
        elif isinstance(node, ast.Name) and node.id in ("float", "complex") and id(node) not in checked:
            token = node.id
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            # `path / "name"` is pathlib; any other `/` gives a float. The token is the
            # whole expression, so an exception covers that division and no other.
            if not (is_path(node.left) or is_path(node.right)):
                token = ast.unparse(node)
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Div):
            token = "/="
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and aliases.get(node.value.id, "random") != "random":
            token = "%s.%s" % (aliases[node.value.id], node.attr)
        elif isinstance(node, ast.Attribute) and node.attr in RANDOM_FLOATS and "random" in modules:
            token = ast.unparse(node)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            prefix = node.module + "." if isinstance(node, ast.ImportFrom) and node.module and not node.level else ""
            for name in [prefix + alias.name for alias in node.names]:
                if name.split(".")[0] in PYTHON_MODULES:
                    yield node.lineno, "import " + name
        if token:
            yield node.lineno, token


# --- Shell -------------------------------------------------------------------

# Shell arithmetic is integer only. These commands are not.
SHELL_WORD = re.compile(r"(?<![\w./-])(?:[gmn]?awk|bc|dc)(?![\w.-])|%[-+ #0-9.*]*[aefgAEFG]\b")


def scan_shell(text):
    blanked = re.sub(r"(?m)(?:^|(?<=\s))#.*$", blank, text)
    for match in SHELL_WORD.finditer(blanked):
        yield blanked.count("\n", 0, match.start()) + 1, match.group()


# --- SQL ---------------------------------------------------------------------

SQL_SKIP = re.compile(r"--[^\n]*|/\*.*?(?:\*/|\Z)|'(?:''|[^'])*'", re.S)
SQL_TYPE = re.compile(r"\b(?:real|float[48]?|double|b?float(?:16|32|64))\b", re.I)


def scan_sql(text):
    # Dollar-quoted bodies are code, so they are scanned.
    blanked = SQL_SKIP.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), text)
    for match in SQL_TYPE.finditer(blanked):
        yield blanked.count("\n", 0, match.start()) + 1, match.group()


# --- JSON, YAML and XML ------------------------------------------------------


class _Float(str):
    """A JSON number written with a fraction or exponent."""


def _walk(node, trail=""):
    """Yield float evidence from a parsed schema, OpenAPI, Avro or data document."""
    if isinstance(node, dict):
        for key, value in node.items():
            here = "%s/%s" % (trail, key)
            if key in ("type", "items", "values", "format"):
                for name in value if isinstance(value, list) else [value]:
                    if isinstance(name, str) and name in ("number", "float", "double"):
                        yield "%s=%s" % (here, name)
            yield from _walk(value, here)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk(value, "%s/%d" % (trail, index))
    elif isinstance(node, (float, _Float)):
        yield "%s=%s" % (trail, node)


def scan_json(text):
    for token in _walk(json.loads(text, parse_float=_Float)):
        yield 0, token


def scan_jsonl(text):
    for number, line in enumerate(text.splitlines(), 1):
        if line.strip():
            for token in _walk(json.loads(line, parse_float=_Float)):
                yield number, token


def scan_yaml(text):
    for document in yaml.safe_load_all(text):
        for token in _walk(document):
            yield 0, token


XML_FLOAT = re.compile(r"""\b(?:primitiveType|type|base)\s*=\s*["'](?:\w+:)?(float|double)["']""")


def scan_xml(text):
    blanked = re.sub(r"<!--.*?-->", lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)
    for match in XML_FLOAT.finditer(blanked):
        yield blanked.count("\n", 0, match.start()) + 1, match.group(1)


SCANNERS = {
    ".go": lambda t: chain(scan_code(t, LEX_GO, GO_WORD, imaginary=True), scan_patterns(t, LEX_GO, GO_PATTERNS, GO_IMPORT)),
    ".proto": lambda t: scan_code(t, LEX_PROTO, PROTO_WORD),
    ".py": scan_python,
    ".sql": scan_sql,
    ".json": scan_json,
    ".avsc": scan_json,
    ".jsonl": scan_jsonl,
    ".ndjson": scan_jsonl,
    ".sh": scan_shell,
    ".yaml": scan_yaml,
    ".yml": scan_yaml,
    ".xml": scan_xml,
    ".xsd": scan_xml,
}
for _ext in (".h", ".hh", ".hpp", ".hxx", ".ipp", ".inc", ".c", ".cc", ".cpp", ".cxx", ".cppm"):
    SCANNERS[_ext] = lambda t: chain(scan_code(t, LEX_CPP, CPP_WORD), scan_patterns(t, LEX_CPP, CPP_PATTERNS))


# --- Driver ------------------------------------------------------------------


def scan_file(root, rel):
    extension = os.path.splitext(rel)[1]
    if extension not in SCANNERS:
        return [Finding(rel, 0, "no scanner for this file type")]
    try:
        with open(os.path.join(root, rel), encoding="utf-8") as handle:
            return [Finding(rel, line, token) for line, token in SCANNERS[extension](handle.read())]
    except (ValueError, SyntaxError, yaml.YAMLError, OSError) as error:
        return [Finding(rel, 0, "unreadable: %s" % " ".join(str(error).split())[:120])]


def scan_trees(root):
    findings, scanned = [], 0
    for tree in TREES:
        for folder, folders, names in os.walk(os.path.join(root, tree)):
            folders[:] = sorted(f for f in folders if f not in IGNORED_FOLDERS)
            for name in sorted(names):
                if REQUIREMENTS.fullmatch(name) or name in IGNORED_NAMES or os.path.splitext(name)[1] in IGNORED_EXTENSIONS:
                    continue
                rel = os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/")
                scanned += 1
                findings += scan_file(root, rel)
    return findings, scanned


def float_samples(root):
    """Paths under the inverted check. An unusable manifest exempts nothing."""
    try:
        with open(os.path.join(root, SAMPLES, "manifest.json"), encoding="utf-8") as handle:
            listed = [(s["file"], s["expect"], s["rejected_by"]) for s in json.load(handle)["samples"]]
    except (OSError, ValueError, KeyError, TypeError):
        return set()
    return {
        SAMPLES + name
        for name in FLOAT_SAMPLES
        if [entry for entry in listed if entry[0] == name] == [(name, "invalid", "lexical")]
    }


def is_float_value(finding):
    """True for a JSON number such as /a=1.5, not for a type name or a read error."""
    return bool(re.fullmatch(r"/.*=-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", finding.token))


def apply_float_samples(findings, samples):
    """Accept the floats in negative samples, and require each sample to have one."""
    proven = {f.path for f in findings if f.path in samples and is_float_value(f)}
    kept = [f for f in findings if not (f.path in samples and is_float_value(f))]
    return kept + [Finding(p, 0, "negative sample is missing its float") for p in sorted(samples - proven)]


def apply_allowlist(findings, entries):
    """Drop reviewed findings. Return (remaining findings, allowlist errors)."""
    errors, allowed = [], {}
    for entry in entries:
        path, token = entry.get("path"), entry.get("token")
        label = "allowlist entry %s %r" % (path, token)
        count = entry.get("count")
        if not all(isinstance(entry.get(k), str) and entry[k].strip() for k in ("path", "token", "reason", "reviewed_by")):
            errors.append(label + ": path, token, reason and reviewed_by are required")
        elif not isinstance(count, int) or isinstance(count, bool) or count < 1:
            errors.append(label + ": count must be a positive integer")
        elif NEVER_ALLOWLIST.search(path) or NEVER_ALLOWLIST.search(token):
            errors.append(label + ": this holds booked values and cannot be allowlisted")
        elif (path, token) in allowed:
            errors.append(label + ": duplicate")
        else:
            allowed[(path, token)] = count
    seen = Counter((f.path, f.token) for f in findings)
    for key, count in allowed.items():
        if seen[key] != count:
            errors.append("allowlist entry %s %r: expected %d, found %d" % (key + (count, seen[key])))
    return [f for f in findings if (f.path, f.token) not in allowed], errors


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=os.path.dirname(os.path.dirname(here)))
    parser.add_argument("--allowlist", default=os.path.join(here, "float_allowlist.json"))
    args = parser.parse_args()
    with open(args.allowlist, encoding="utf-8") as handle:
        entries = json.load(handle)["allow"]
    findings, scanned = scan_trees(args.root)
    samples = float_samples(args.root)
    findings, errors = apply_allowlist(apply_float_samples(findings, samples), entries)
    for finding in findings:
        where = "%s:%d" % (finding.path, finding.line) if finding.line else finding.path
        print("%s: %s" % (where, finding.token), file=sys.stderr)
    for error in errors:
        print(error, file=sys.stderr)
    if findings or errors:
        print("lint_no_float: FAILED, %d finding(s), %d allowlist error(s)" % (len(findings), len(errors)), file=sys.stderr)
        return 1
    print("lint_no_float: ok (%d files, %d allowlisted, %d negative samples hold a float)" % (scanned, len(entries), len(samples)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
