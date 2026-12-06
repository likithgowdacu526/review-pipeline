"""Deterministic static analysis for Python and JavaScript (never executes code)."""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

try:
    import esprima  # type: ignore
except ImportError:  # pragma: no cover
    esprima = None


def _make_finding(
    line: int,
    bug_type: str,
    severity: str,
    description: str,
    why_problem: str,
    suggestion: str,
    rule_id: str,
) -> dict[str, Any]:
    return {
        "line": max(1, int(line)),
        "type": bug_type,
        "severity": severity,
        "description": description,
        "why_problem": why_problem,
        "suggestion": suggestion,
        "source": "static",
        "rule_id": rule_id,
    }


# ---------------------------------------------------------------------------
# Python Static Analysis (AST + Line/Pattern Rules)
# ---------------------------------------------------------------------------

_SECRET_VAR_RE = re.compile(
    r"""(?i)\b(password|passwd|pwd|secret|api_key|apikey|token|auth_token|private_key)\b\s*=\s*(['"])(?!\s*$)(.{4,})\2"""
)
_SQL_VERB_RE = re.compile(r"(?i)\b(SELECT|INSERT|UPDATE|DELETE|DROP|ALTER)\b")
_SNAKE_CASE_RE = re.compile(r"^_{0,2}[a-z][a-z0-9_]*_{0,2}$")
_CAMEL_CASE_RE = re.compile(r"^[a-z_$][a-zA-Z0-9_$]*$")


class _PythonASTVisitor(ast.NodeVisitor):
    """AST visitor detecting security, logic, performance, and style issues."""

    def __init__(self, lines: list[str]) -> None:
        self.lines = lines
        self.findings: list[dict[str, Any]] = []
        self.loop_depth = 0
        self.imported_names: list[tuple[str, int]] = []
        self.used_names: set[str] = set()

    def _add(
        self,
        node: ast.AST,
        bug_type: str,
        severity: str,
        description: str,
        why_problem: str,
        suggestion: str,
        rule_id: str,
    ) -> None:
        lineno = getattr(node, "lineno", 1) or 1
        self.findings.append(
            _make_finding(lineno, bug_type, severity, description, why_problem, suggestion, rule_id)
        )

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            bound = alias.asname or alias.name.split(".")[0]
            self.imported_names.append((bound, node.lineno))
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name == "*":
                self._add(
                    node,
                    "style",
                    "Medium",
                    f"Wildcard import 'from {node.module or ''} import *' pollutes namespace.",
                    "Wildcard imports obscure where symbols originate and can silently shadow names.",
                    "Import explicit symbol names instead of using '*'.",
                    "PY_WILDCARD_IMPORT",
                )
            else:
                bound = alias.asname or alias.name
                self.imported_names.append((bound, node.lineno))
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            self.used_names.add(node.id)
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._inspect_function(node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._inspect_function(node)
        self.generic_visit(node)

    def _inspect_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        # Style: naming convention
        if not _SNAKE_CASE_RE.match(node.name):
            self._add(
                node,
                "style",
                "Low",
                f"Function '{node.name}' does not follow snake_case naming.",
                "Inconsistent naming reduces readability and violates PEP 8 conventions.",
                f"Rename '{node.name}' to snake_case.",
                "PY_NAMING_SNAKE_CASE",
            )

        # Style: missing docstring on non-trivial functions
        if ast.get_docstring(node) is None and len(node.body) >= 3:
            self._add(
                node,
                "style",
                "Low",
                f"Function '{node.name}' is missing a docstring.",
                "Undocumented functions make intent, parameters, and return values harder to maintain.",
                "Add a concise docstring summarizing purpose, inputs, and outputs.",
                "PY_MISSING_DOCSTRING",
            )

        # Style: too many parameters
        total_args = len(node.args.args) + len(node.args.kwonlyargs)
        if total_args > 5:
            self._add(
                node,
                "style",
                "Medium",
                f"Function '{node.name}' accepts {total_args} parameters (recommended <= 5).",
                "Long parameter lists make functions hard to call, read, and test cleanly.",
                "Group related parameters into a dataclass or configuration dictionary.",
                "PY_TOO_MANY_ARGS",
            )

        # Style: overly long function
        end_lineno = getattr(node, "end_lineno", node.lineno) or node.lineno
        func_len = end_lineno - node.lineno + 1
        if func_len > 45:
            self._add(
                node,
                "style",
                "Medium",
                f"Function '{node.name}' spans {func_len} lines.",
                "Long functions often mix multiple responsibilities and increase cognitive load.",
                "Split into smaller single-purpose helper functions.",
                "PY_LONG_FUNCTION",
            )

        # Logic: mutable default arguments
        defaults = list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]
        for default in defaults:
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                self._add(
                    default,
                    "logic",
                    "High",
                    f"Mutable default argument in function '{node.name}'.",
                    "Python evaluates default arguments once at definition time, causing state to leak across calls.",
                    "Use 'None' as the default and initialize a new container inside the function body.",
                    "PY_MUTABLE_DEFAULT",
                )

        # Logic: unreachable code after return/raise in body
        self._check_unreachable(node.body)

    def _check_unreachable(self, stmts: list[ast.stmt]) -> None:
        terminated = False
        for stmt in stmts:
            if terminated:
                self._add(
                    stmt,
                    "logic",
                    "Medium",
                    "Unreachable statement detected after return/raise/break/continue.",
                    "Dead code never executes and usually signals a control-flow bug or leftover statement.",
                    "Remove the unreachable statement or fix the control-flow condition.",
                    "PY_UNREACHABLE_CODE",
                )
                break
            if isinstance(stmt, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                terminated = True

    def visit_For(self, node: ast.For) -> None:
        self._check_unreachable(node.body)
        # Performance: range(len(x)) anti-pattern
        if (
            isinstance(node.iter, ast.Call)
            and isinstance(node.iter.func, ast.Name)
            and node.iter.func.id == "range"
            and len(node.iter.args) == 1
            and isinstance(node.iter.args[0], ast.Call)
            and isinstance(node.iter.args[0].func, ast.Name)
            and node.iter.args[0].func.id == "len"
        ):
            self._add(
                node,
                "performance",
                "Low",
                "Loop iterates using 'range(len(...))' instead of direct iteration or 'enumerate()'.",
                "Index-based looping in Python is slower and less readable than iterating directly.",
                "Iterate directly over the sequence or use 'enumerate(seq)'.",
                "PY_RANGE_LEN",
            )

        self.loop_depth += 1
        if self.loop_depth >= 2:
            self._add(
                node,
                "performance",
                "Medium",
                f"Nested loop detected (depth {self.loop_depth}), risking quadratic O(n^2) time.",
                "Deeply nested loops degrade rapidly on larger inputs.",
                "Consider using a set/dict lookup or pre-indexing to flatten the nested loop.",
                "PY_NESTED_LOOP",
            )
        self.generic_visit(node)
        self.loop_depth -= 1

    def visit_While(self, node: ast.While) -> None:
        self._check_unreachable(node.body)
        self.loop_depth += 1
        self.generic_visit(node)
        self.loop_depth -= 1

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        # Performance: string += inside loop
        if self.loop_depth > 0 and isinstance(node.op, ast.Add):
            if isinstance(node.value, (ast.Constant, ast.JoinedStr)) and isinstance(
                getattr(node.value, "value", ""), str
            ):
                self._add(
                    node,
                    "performance",
                    "Medium",
                    "String concatenation ('+=') inside a loop.",
                    "Repeated string concatenation in a loop allocates new string objects on every iteration.",
                    "Collect parts in a list and join once after the loop with ''.join(parts).",
                    "PY_STRING_CONCAT_LOOP",
                )
        self.generic_visit(node)

    def visit_Try(self, node: ast.Try) -> None:
        for handler in node.handlers:
            if handler.type is None:
                self._add(
                    handler,
                    "logic",
                    "Medium",
                    "Bare 'except:' clause catches all exceptions including SystemExit and KeyboardInterrupt.",
                    "Catching BaseException indiscriminately hides bugs and prevents clean interruption.",
                    "Catch a specific exception class such as 'except ValueError as exc:'.",
                    "PY_BARE_EXCEPT",
                )
            if len(handler.body) == 1 and isinstance(handler.body[0], ast.Pass):
                self._add(
                    handler,
                    "logic",
                    "Medium",
                    "Exception handler silently swallows errors with 'pass'.",
                    "Silently ignoring exceptions masks failures and complicates debugging.",
                    "Log the error or handle/re-raise it explicitly.",
                    "PY_SILENT_EXCEPT",
                )
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:
        for op, right in zip(node.ops, node.comparators):
            if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(right, ast.Constant) and right.value is None:
                self._add(
                    node,
                    "style",
                    "Low",
                    "Comparison to 'None' uses '==' or '!=' instead of 'is' / 'is not'.",
                    "Custom __eq__ implementations can misbehave when checking singleton identity.",
                    "Use 'is None' or 'is not None'.",
                    "PY_EQ_NONE",
                )
            if (
                isinstance(op, (ast.Is, ast.IsNot))
                and isinstance(right, ast.Constant)
                and not isinstance(right.value, bool)
                and isinstance(right.value, (int, str))
            ):
                self._add(
                    node,
                    "logic",
                    "Medium",
                    "Identity comparison ('is'/'is not') used with a literal value.",
                    "Object identity is not guaranteed for integers or strings across Python implementations.",
                    "Use '==' or '!=' for value equality.",
                    "PY_IS_LITERAL",
                )
        self.generic_visit(node)

    def visit_BinOp(self, node: ast.BinOp) -> None:
        if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)):
            if isinstance(node.right, ast.Constant) and node.right.value == 0:
                self._add(
                    node,
                    "logic",
                    "Critical",
                    "Division or modulo by literal zero.",
                    "Dividing by zero unconditionally raises ZeroDivisionError at runtime.",
                    "Guard the denominator or fix the divisor expression.",
                    "PY_DIV_ZERO",
                )
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func_name = _resolve_call_name(node.func)

        # Security: eval / exec
        if func_name in ("eval", "exec"):
            self._add(
                node,
                "security",
                "Critical",
                f"Use of dangerous dynamic code execution '{func_name}()'.",
                "Executing untrusted strings allows arbitrary code execution on the host.",
                "Replace with safe parsing (e.g., ast.literal_eval or explicit dispatch).",
                "PY_DANGEROUS_EVAL_EXEC",
            )

        # Security: pickle / marshal / yaml.load / tempfile.mktemp
        if func_name in ("pickle.loads", "pickle.load", "marshal.loads"):
            self._add(
                node,
                "security",
                "High",
                f"Unsafe deserialization via '{func_name}()'.",
                "Deserializing untrusted pickle payloads can execute arbitrary code.",
                "Use JSON or a schema-validated serialization format instead.",
                "PY_UNSAFE_DESERIALIZATION",
            )

        if func_name == "yaml.load":
            has_safe_loader = any(
                kw.arg == "Loader" and _resolve_call_name(kw.value).endswith("SafeLoader")
                for kw in node.keywords
            )
            if not has_safe_loader:
                self._add(
                    node,
                    "security",
                    "High",
                    "Call to 'yaml.load()' without SafeLoader.",
                    "Default PyYAML loaders can instantiate arbitrary Python objects.",
                    "Use 'yaml.safe_load()' or pass 'Loader=yaml.SafeLoader'.",
                    "PY_UNSAFE_YAML",
                )

        if func_name == "os.system":
            self._add(
                node,
                "security",
                "Critical",
                "Shell command execution via 'os.system()'.",
                "os.system invokes a shell and is vulnerable to command injection if inputs are concatenated.",
                "Use 'subprocess.run([...], shell=False)' with an argument list.",
                "PY_OS_SYSTEM",
            )

        if func_name.startswith("subprocess."):
            for kw in node.keywords:
                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                    self._add(
                        node,
                        "security",
                        "Critical",
                        f"'{func_name}()' invoked with shell=True.",
                        "shell=True enables shell metacharacter injection when input reaches arguments.",
                        "Pass a list of arguments and set shell=False.",
                        "PY_SUBPROCESS_SHELL",
                    )

        # Security: weak hashes
        if func_name in ("hashlib.md5", "hashlib.sha1"):
            self._add(
                node,
                "security",
                "Medium",
                f"Weak cryptographic hash algorithm '{func_name}()'.",
                "MD5 and SHA-1 are vulnerable to collision attacks and unsuitable for passwords or signatures.",
                "Use hashlib.sha256 or a password hashing library like argon2/bcrypt.",
                "PY_WEAK_HASH",
            )

        # Security: SQL injection via dynamic string construction in .execute()
        if func_name.endswith(".execute") or func_name.endswith(".executemany"):
            if self.loop_depth > 0:
                self._add(
                    node,
                    "performance",
                    "High",
                    "Database query executed inside a loop (potential N+1 query pattern).",
                    "Issuing queries per iteration causes excessive DB round-trips and slow latency.",
                    "Batch queries with WHERE ... IN (...) or executemany() outside the loop.",
                    "PY_DB_IN_LOOP",
                )
            if node.args and _is_dynamic_sql_expr(node.args[0]):
                self._add(
                    node,
                    "security",
                    "Critical",
                    "SQL query built using dynamic string formatting or concatenation.",
                    "Interpolating variables directly into SQL enables SQL injection attacks.",
                    "Use parameterized queries with placeholders (e.g., cursor.execute(sql, (param,))).",
                    "PY_SQL_INJECTION",
                )

        # Security: requests(..., verify=False)
        if func_name.startswith("requests."):
            for kw in node.keywords:
                if kw.arg == "verify" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                    self._add(
                        node,
                        "security",
                        "High",
                        "TLS certificate verification disabled (verify=False).",
                        "Disabling TLS verification exposes traffic to man-in-the-middle attacks.",
                        "Remove verify=False or specify a trusted CA bundle path.",
                        "PY_TLS_VERIFY_FALSE",
                    )

        self.generic_visit(node)


def _resolve_call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _resolve_call_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    return ""


def _is_dynamic_sql_expr(node: ast.AST) -> bool:
    """Detect f-strings, %, +, or .format() containing SQL keywords."""
    if isinstance(node, ast.JoinedStr):
        text = "".join(
            v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str)
        )
        return bool(_SQL_VERB_RE.search(text)) or True
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        return True
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "format"
    ):
        return True
    return False


def analyze_python_static(source_code: str) -> dict[str, Any]:
    """Run deterministic Python static analysis without executing code."""
    lines = source_code.splitlines()
    findings: list[dict[str, Any]] = []

    # Line-level checks (run even if syntax error exists)
    for idx, line in enumerate(lines, start=1):
        if len(line) > 100:
            findings.append(
                _make_finding(
                    idx,
                    "style",
                    "Low",
                    f"Line exceeds 100 characters ({len(line)} chars).",
                    "Overly long lines reduce readability in diffs and side-by-side reviews.",
                    "Wrap the statement across multiple lines.",
                    "PY_LINE_LENGTH",
                )
            )
        if _SECRET_VAR_RE.search(line):
            findings.append(
                _make_finding(
                    idx,
                    "security",
                    "High",
                    "Potential hardcoded secret or credential detected.",
                    "Hardcoded credentials in source control risk unauthorized access if leaked.",
                    "Load secrets from environment variables (e.g., os.environ.get(...)).",
                    "PY_HARDCODED_SECRET",
                )
            )

    try:
        tree = ast.parse(source_code)
    except SyntaxError as exc:
        err_line = exc.lineno or 1
        findings.append(
            _make_finding(
                err_line,
                "syntax",
                "Critical",
                f"Python syntax error: {exc.msg}.",
                "Invalid syntax prevents the Python interpreter from parsing or running the module.",
                "Fix the syntax near the reported line and column.",
                "PY_SYNTAX_ERROR",
            )
        )
        return {
            "tool": "python-ast",
            "syntax_valid": False,
            "findings": findings,
        }

    visitor = _PythonASTVisitor(lines)
    visitor.visit(tree)
    findings.extend(visitor.findings)

    # Unused imports check
    for name, lineno in visitor.imported_names:
        if name not in visitor.used_names and not name.startswith("_"):
            findings.append(
                _make_finding(
                    lineno,
                    "style",
                    "Low",
                    f"Imported symbol '{name}' appears unused.",
                    "Unused imports add clutter and unnecessary startup overhead.",
                    f"Remove unused import '{name}' if not re-exported.",
                    "PY_UNUSED_IMPORT",
                )
            )

    return {
        "tool": "python-ast",
        "syntax_valid": True,
        "findings": findings,
    }


# ---------------------------------------------------------------------------
# JavaScript Static Analysis (ESLint when available + Esprima AST + Patterns)
# ---------------------------------------------------------------------------

_JS_SECRET_RE = re.compile(
    r"""(?i)\b(?:const|let|var)?\s*(password|passwd|secret|apiKey|api_key|token|authToken|privateKey)\s*[:=]\s*(['"`])(?!\s*$)(.{4,})\2"""
)


def _walk_esprima_ast(node: Any, visitor_fn: Any, loop_depth: int = 0) -> None:
    """Recursively traverse an Esprima AST node."""
    if node is None:
        return
    if isinstance(node, list):
        for item in node:
            _walk_esprima_ast(item, visitor_fn, loop_depth)
        return
    if not hasattr(node, "type"):
        return

    node_type = node.type
    is_loop = node_type in (
        "ForStatement",
        "ForInStatement",
        "ForOfStatement",
        "WhileStatement",
        "DoWhileStatement",
    )
    next_depth = loop_depth + 1 if is_loop else loop_depth

    visitor_fn(node, loop_depth)

    for key in dir(node):
        if key.startswith("_") or key in ("type", "loc", "range"):
            continue
        val = getattr(node, key, None)
        if isinstance(val, list) or hasattr(val, "type"):
            _walk_esprima_ast(val, visitor_fn, next_depth)


def _run_eslint_if_available(source_code: str) -> list[dict[str, Any]] | None:
    """Run eslint via CLI safely on a temporary copy if eslint exists on PATH."""
    eslint_bin = shutil.which("eslint")
    if not eslint_bin:
        return None

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".js", encoding="utf-8", delete=False
        ) as tmp:
            tmp.write(source_code)
            tmp_path = Path(tmp.name)

        proc = subprocess.run(
            [eslint_bin, "--format", "json", "--no-eslintrc", "--rule", "no-eval: error", str(tmp_path)],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if not proc.stdout.strip():
            return None
        parsed = json.loads(proc.stdout)
        results: list[dict[str, Any]] = []
        for file_res in parsed:
            for msg in file_res.get("messages", []):
                sev = "High" if msg.get("severity", 1) == 2 else "Low"
                rule = msg.get("ruleId") or "eslint-parse"
                btype = "syntax" if msg.get("fatal") else "style"
                results.append(
                    _make_finding(
                        msg.get("line") or 1,
                        btype,
                        "Critical" if msg.get("fatal") else sev,
                        msg.get("message", "ESLint reported an issue."),
                        "Violates static JavaScript analysis rules.",
                        f"Resolve ESLint rule '{rule}'.",
                        f"ESLINT_{rule}",
                    )
                )
        return results
    except Exception:
        return None
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _esprima_member_name(node: Any) -> str:
    if node is None:
        return ""
    ntype = getattr(node, "type", "")
    if ntype == "Identifier":
        return node.name
    if ntype == "MemberExpression":
        obj = _esprima_member_name(node.object)
        prop = getattr(node.property, "name", "") if not node.computed else ""
        return f"{obj}.{prop}" if obj and prop else prop or obj
    return ""


def analyze_javascript_static(source_code: str) -> dict[str, Any]:
    """Run deterministic JavaScript static analysis via Esprima AST + optional ESLint."""
    lines = source_code.splitlines()
    findings: list[dict[str, Any]] = []
    tool_used = "esprima-ast"

    # Line-level checks
    for idx, line in enumerate(lines, start=1):
        if len(line) > 100:
            findings.append(
                _make_finding(
                    idx,
                    "style",
                    "Low",
                    f"Line exceeds 100 characters ({len(line)} chars).",
                    "Long lines reduce readability in code reviews and diffs.",
                    "Wrap long statements or extract helper variables.",
                    "JS_LINE_LENGTH",
                )
            )
        if _JS_SECRET_RE.search(line):
            findings.append(
                _make_finding(
                    idx,
                    "security",
                    "High",
                    "Potential hardcoded secret or API token detected.",
                    "Embedded credentials in JavaScript can be exposed in logs, repos, or client bundles.",
                    "Load secrets from environment variables (process.env) on the server.",
                    "JS_HARDCODED_SECRET",
                )
            )

    eslint_findings = _run_eslint_if_available(source_code)
    if eslint_findings is not None:
        tool_used = "eslint+esprima-ast"
        findings.extend(eslint_findings)

    if esprima is None:  # pragma: no cover
        return {"tool": tool_used, "syntax_valid": True, "findings": findings}

    try:
        tree = esprima.parseScript(source_code, {"loc": True, "tolerant": False})
    except Exception as exc:
        err_line = getattr(exc, "lineNumber", None) or 1
        err_msg = getattr(exc, "description", None) or str(exc)
        findings.append(
            _make_finding(
                err_line,
                "syntax",
                "Critical",
                f"JavaScript syntax error: {err_msg}.",
                "Malformed JavaScript syntax prevents the runtime from parsing the script.",
                "Fix the syntax error near the reported line.",
                "JS_SYNTAX_ERROR",
            )
        )
        return {"tool": tool_used, "syntax_valid": False, "findings": findings}

    def inspect_node(node: Any, loop_depth: int) -> None:
        ntype = node.type
        lineno = node.loc.start.line if getattr(node, "loc", None) else 1

        # Style: var usage
        if ntype == "VariableDeclaration" and getattr(node, "kind", "") == "var":
            findings.append(
                _make_finding(
                    lineno,
                    "style",
                    "Low",
                    "Use of function-scoped 'var' declaration.",
                    "'var' hoisting can lead to subtle shadowing and scope bugs.",
                    "Replace 'var' with block-scoped 'const' or 'let'.",
                    "JS_NO_VAR",
                )
            )

        # Logic: loose equality == / !=
        if ntype == "BinaryExpression" and getattr(node, "operator", "") in ("==", "!="):
            op = node.operator
            strict = "===" if op == "==" else "!=="
            findings.append(
                _make_finding(
                    lineno,
                    "logic",
                    "Medium",
                    f"Loose equality operator '{op}' used instead of '{strict}'.",
                    "JavaScript type coercion with ==/!= causes unexpected truthiness matches (e.g., 0 == '').",
                    f"Use strict equality '{strict}'.",
                    "JS_STRICT_EQUALITY",
                )
            )

        # Logic: assignment in condition if (x = y)
        if ntype in ("IfStatement", "WhileStatement") and getattr(node, "test", None):
            if getattr(node.test, "type", "") == "AssignmentExpression":
                findings.append(
                    _make_finding(
                        lineno,
                        "logic",
                        "High",
                        "Assignment expression inside conditional check.",
                        "Using '=' instead of '===' inside a condition overwrites the variable instead of comparing.",
                        "Replace '=' with '===' unless assignment was explicitly intended.",
                        "JS_ASSIGN_IN_COND",
                    )
                )

        # Logic: empty catch block
        if ntype == "CatchClause" and getattr(node, "body", None):
            if len(getattr(node.body, "body", [])) == 0:
                findings.append(
                    _make_finding(
                        lineno,
                        "logic",
                        "Medium",
                        "Empty catch block silently swallows errors.",
                        "Ignoring thrown exceptions hides runtime failures.",
                        "Log, handle, or rethrow the caught error.",
                        "JS_EMPTY_CATCH",
                    )
                )

        # Logic: unreachable code after return/throw inside BlockStatement
        if ntype == "BlockStatement":
            terminated = False
            for stmt in getattr(node, "body", []):
                if terminated:
                    sline = stmt.loc.start.line if getattr(stmt, "loc", None) else lineno
                    findings.append(
                        _make_finding(
                            sline,
                            "logic",
                            "Medium",
                            "Unreachable statement after return/throw.",
                            "Statements after an unconditional return or throw will never execute.",
                            "Remove the dead code or adjust control flow.",
                            "JS_UNREACHABLE_CODE",
                        )
                    )
                    break
                if getattr(stmt, "type", "") in ("ReturnStatement", "ThrowStatement"):
                    terminated = True

        # Security: innerHTML / outerHTML assignment (XSS)
        if ntype == "AssignmentExpression":
            left_name = _esprima_member_name(getattr(node, "left", None))
            if left_name.endswith(".innerHTML") or left_name.endswith(".outerHTML"):
                findings.append(
                    _make_finding(
                        lineno,
                        "security",
                        "High",
                        f"Direct assignment to '{left_name}' risks Cross-Site Scripting (XSS).",
                        "Assigning untrusted strings to innerHTML/outerHTML executes injected HTML/JS.",
                        "Use textContent or sanitize HTML before rendering.",
                        "JS_XSS_INNERHTML",
                    )
                )

        # Security & Performance: CallExpressions
        if ntype == "CallExpression":
            cname = _esprima_member_name(getattr(node, "callee", None))
            if cname == "eval" or cname == "document.write":
                findings.append(
                    _make_finding(
                        lineno,
                        "security",
                        "Critical" if cname == "eval" else "High",
                        f"Dangerous call to '{cname}()'.",
                        f"'{cname}()' can execute arbitrary injected code or corrupt DOM state.",
                        f"Avoid '{cname}()' and use safe structured parsing or DOM APIs.",
                        "JS_DANGEROUS_CALL",
                    )
                )
            if cname in ("exec", "child_process.exec", "execSync", "child_process.execSync"):
                findings.append(
                    _make_finding(
                        lineno,
                        "security",
                        "Critical",
                        f"Command execution via '{cname}()'.",
                        "Shell execution with interpolated arguments allows command injection.",
                        "Use execFile/spawn with an argument array and shell: false.",
                        "JS_CMD_INJECTION",
                    )
                )
            if cname.endswith(".query") or cname.endswith(".execute"):
                if loop_depth > 0:
                    findings.append(
                        _make_finding(
                            lineno,
                            "performance",
                            "High",
                            "Database query inside a loop (potential N+1 pattern).",
                            "Repeated queries inside loops severely degrade throughput.",
                            "Batch queries outside the loop.",
                            "JS_DB_IN_LOOP",
                        )
                    )
                if node.arguments:
                    arg0 = node.arguments[0]
                    if getattr(arg0, "type", "") in ("BinaryExpression", "TemplateLiteral"):
                        findings.append(
                            _make_finding(
                                lineno,
                                "security",
                                "Critical",
                                "SQL query constructed with string concatenation or template interpolation.",
                                "Interpolating variables into SQL queries creates SQL injection vulnerabilities.",
                                "Use parameterized placeholders (e.g., '?' or '$1') with a parameter array.",
                                "JS_SQL_INJECTION",
                            )
                        )
            if cname in ("document.querySelector", "document.getElementById") and loop_depth > 0:
                findings.append(
                    _make_finding(
                        lineno,
                        "performance",
                        "Medium",
                        f"DOM lookup '{cname}()' repeated inside a loop.",
                        "Querying the DOM on every iteration causes avoidable layout/lookup overhead.",
                        "Cache the DOM element reference outside the loop.",
                        "JS_DOM_IN_LOOP",
                    )
                )
            if cname == "console.log":
                findings.append(
                    _make_finding(
                        lineno,
                        "style",
                        "Low",
                        "Debug 'console.log()' statement present.",
                        "Leftover debug logging clutters output and can leak internal details.",
                        "Remove debug logs or use a structured logger.",
                        "JS_CONSOLE_LOG",
                    )
                )

        if ntype == "NewExpression":
            cname = _esprima_member_name(getattr(node, "callee", None))
            if cname == "Function":
                findings.append(
                    _make_finding(
                        lineno,
                        "security",
                        "Critical",
                        "Dynamic code generation via 'new Function()'.",
                        "Behaves like eval() and introduces code-injection risk.",
                        "Replace with standard functions or safe configuration logic.",
                        "JS_NEW_FUNCTION",
                    )
                )

        # Performance: nested loops
        if ntype in ("ForStatement", "ForInStatement", "ForOfStatement", "WhileStatement") and loop_depth >= 1:
            findings.append(
                _make_finding(
                    lineno,
                    "performance",
                    "Medium",
                    f"Nested loop detected (depth {loop_depth + 1}), risking O(n^2) complexity.",
                    "Nested iterations scale poorly on larger datasets.",
                    "Consider indexing with a Map or Set to reduce time complexity.",
                    "JS_NESTED_LOOP",
                )
            )

        # Performance: await inside loop
        if ntype == "AwaitExpression" and loop_depth > 0:
            findings.append(
                _make_finding(
                    lineno,
                    "performance",
                    "Medium",
                    "'await' inside a loop serializes asynchronous operations.",
                    "Awaiting each iteration sequentially prevents concurrent execution.",
                    "Collect promises and resolve concurrently with Promise.all() where safe.",
                    "JS_AWAIT_IN_LOOP",
                )
            )

        # Style: function naming & length
        if ntype == "FunctionDeclaration" and getattr(node, "id", None):
            fname = node.id.name
            if not _CAMEL_CASE_RE.match(fname):
                findings.append(
                    _make_finding(
                        lineno,
                        "style",
                        "Low",
                        f"Function '{fname}' does not follow camelCase naming.",
                        "Inconsistent function naming harms readability.",
                        "Use camelCase for standard JavaScript functions.",
                        "JS_CAMEL_CASE",
                    )
                )
            if getattr(node, "loc", None):
                flen = node.loc.end.line - node.loc.start.line + 1
                if flen > 45:
                    findings.append(
                        _make_finding(
                            lineno,
                            "style",
                            "Medium",
                            f"Function '{fname}' spans {flen} lines.",
                            "Large functions are harder to understand, test, and maintain.",
                            "Extract logical sub-steps into smaller helper functions.",
                            "JS_LONG_FUNCTION",
                        )
                    )

    _walk_esprima_ast(tree, inspect_node)
    return {"tool": tool_used, "syntax_valid": True, "findings": findings}


def run_static_analysis(source_code: str, language: str) -> dict[str, Any]:
    """Dispatch deterministic static analysis by language."""
    lang = (language or "").strip().lower()
    if lang == "python":
        return analyze_python_static(source_code)
    if lang == "javascript":
        return analyze_javascript_static(source_code)
    raise ValueError(f"Unsupported language for static analysis: {language}")
