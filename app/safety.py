"""SQL 安全校验（本项目核心）。

LLM 生成的 SQL 一律视为不可信输入，执行前必须通过本模块校验，
执行时再由只读连接 + sqlite authorizer 做第二道防线（见 executor.py）。

校验层（任一失败即拒绝，并给出明确原因）：
1. 结构层：非空、禁止注释（-- 与 /* */）、禁止多语句（; 分隔）；
2. 语句层：仅允许 SELECT / WITH ... SELECT，拒绝一切写操作与 DDL；
3. 函数层：函数白名单，拦截 load_extension/readfile 等危险函数；
4. 对象层：表白名单 + 列白名单（限定列校验所属表，未限定列校验全库列集
   与查询内定义的别名/CTE），拒绝 sqlite_master 等系统表；
5. 资源层：自动注入 LIMIT，未写时注入默认值，超上限时截断到上限。

说明：这是面向个人项目的纵深防御实现，不替代生产环境中
数据库账号最小权限、参数化查询与专业 SQL 解析器（如 sqlglot）等措施。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .schema import Schema

FORBIDDEN_KEYWORDS = {
    "insert", "update", "delete", "drop", "alter", "create", "pragma",
    "attach", "detach", "vacuum", "reindex", "replace", "truncate",
    "grant", "revoke", "analyze",
}
ALLOWED_FUNCTIONS = {
    "count", "sum", "avg", "min", "max", "round", "coalesce", "ifnull",
    "nullif", "abs", "length", "upper", "lower", "substr", "trim",
    "date", "strftime", "cast", "total", "group_concat", "typeof",
    "printf", "instr", "replace_str",  # replace 函数与 REPLACE 语句同名，单独拦截见下
}
DANGEROUS_FUNCTIONS = {
    "load_extension", "readfile", "writefile", "fts3_tokenizer",
    "sqlite_dbpage", "sqlite_dbdata", "pragma_table_info",
}
KEYWORDS = {
    "select", "from", "where", "group", "by", "order", "having", "limit",
    "offset", "join", "left", "right", "inner", "outer", "full", "cross",
    "on", "as", "and", "or", "not", "in", "is", "null", "like", "glob",
    "between", "case", "when", "then", "else", "end", "distinct", "all",
    "union", "intersect", "except", "asc", "desc", "with", "recursive",
    "exists", "cast", "collate", "nocase", "escape", "isnull", "notnull",
    "true", "false", "over", "partition", "window", "rows", "range",
    "unbounded", "preceding", "following", "current", "row",
}
_IDENT = r"[A-Za-z_][A-Za-z0-9_]*"


@dataclass
class ValidationResult:
    ok: bool
    sql: str = ""                      # 校验通过后可执行的 SQL（含 LIMIT 注入）
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # terminal=True 表示恶意/越权类失败，不应进入纠错重试；False 表示可修复类（如列名错误）
    terminal: bool = True


def _strip_literals(sql: str) -> str:
    """移除字符串字面量，避免把字面量内容误判为关键字/标识符。"""
    return re.sub(r"'(?:[^']|'')*'", "''", sql)


def validate_sql(sql: str, schema: Schema, *, default_limit: int = 200,
                 max_limit: int = 500) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []
    if sql is None or not str(sql).strip():
        return ValidationResult(False, errors=["SQL 为空"])
    raw = str(sql).strip()

    # 1) 结构层：注释与多语句
    if "--" in raw or "/*" in raw or "*/" in raw:
        errors.append("禁止 SQL 注释（疑似注释注入）")
    body = raw[:-1].strip() if raw.endswith(";") else raw
    if ";" in _strip_literals(body):
        errors.append("禁止多语句（检测到分号分隔的多个语句）")
    if errors:
        return ValidationResult(False, errors=errors, terminal=True)

    scrubbed = _strip_literals(body)
    lower = scrubbed.lower()
    tokens = re.findall(_IDENT, lower)

    # 2) 语句层：仅 SELECT / WITH
    first = tokens[0] if tokens else ""
    if first not in ("select", "with"):
        return ValidationResult(False, terminal=True, errors=[
            f"仅允许只读查询（SELECT/WITH），拒绝以 {first.upper() or '空'} 开头的语句"])
    for kw in sorted(FORBIDDEN_KEYWORDS & set(tokens)):
        # REPLACE 作为字符串函数出现在函数位时也拒绝：口径从严，避免歧义
        errors.append(f"禁止关键字 {kw.upper()}（只读校验）")
    if "into" in tokens:
        errors.append("禁止 SELECT INTO（写操作）")
    if errors:
        return ValidationResult(False, errors=errors, terminal=True)

    # 3) 函数层：白名单
    funcs = set(re.findall(rf"({_IDENT})\s*\(", lower))
    dangerous = funcs & DANGEROUS_FUNCTIONS
    if dangerous:
        return ValidationResult(False, terminal=True, errors=[
            f"禁止危险函数: {', '.join(sorted(dangerous))}"])
    unknown_funcs = {f for f in funcs if f not in ALLOWED_FUNCTIONS
                     and f not in KEYWORDS and f not in ("values",)}
    # 子查询/CTE 名后跟括号等情形由表校验兜底；未知函数从严拒绝
    if unknown_funcs:
        return ValidationResult(False, terminal=True, errors=[
            f"函数不在白名单内: {', '.join(sorted(unknown_funcs))}"])

    # 4) 对象层：表白名单（含 CTE 名）
    cte_names = set(re.findall(rf"(?:with|,)\s+({_IDENT})\s+as\s*\(", lower))
    table_refs = re.findall(rf"\b(?:from|join)\s+\"?({_IDENT})\"?", lower)
    alias_of: dict[str, str] = {}   # 别名 -> 真实表
    for m in re.finditer(rf"\b(?:from|join)\s+\"?({_IDENT})\"?(?:\s+(?:as\s+)?({_IDENT}))?", lower):
        table, alias = m.group(1), m.group(2)
        if alias and alias not in KEYWORDS:
            alias_of[alias] = table
    bad_tables = [t for t in table_refs
                  if t not in schema.table_names and t not in cte_names]
    if bad_tables:
        return ValidationResult(False, terminal=True, errors=[
            f"表不在白名单内: {', '.join(sorted(set(bad_tables)))}"
            f"（允许: {', '.join(sorted(schema.table_names))}）"])
    if not table_refs:
        return ValidationResult(False, terminal=False,
                                errors=["未找到 FROM 表，无法校验数据来源"])

    # 列白名单：限定列 t.col 校验所属表；未限定标识符校验列集/别名/关键字
    defined_aliases = set(re.findall(rf"\bas\s+\"?({_IDENT})\"?", lower)) | set(alias_of)
    # 无 AS 的列别名：SELECT expr alias（保守收集：逗号/括号后紧跟的标识符不在此列）
    for m in re.finditer(rf"\)\s+({_IDENT})\b", lower):
        if m.group(1) not in KEYWORDS:
            defined_aliases.add(m.group(1))

    fixable: list[str] = []
    for qual, col in re.findall(rf"\b({_IDENT})\.({_IDENT}|\*)", lower):
        real = alias_of.get(qual, qual)
        if col == "*":
            continue
        if real in cte_names:
            continue
        if real not in schema.tables:
            fixable.append(f"未知表别名或表: {qual}")
        elif col not in schema.tables[real].column_names:
            fixable.append(f"列 {qual}.{col} 不存在于表 {real}")
    # 未限定标识符：去掉限定列、函数名、表名、别名、关键字后，剩余应为列名
    rest = re.sub(rf"\b{_IDENT}\.({_IDENT}|\*)", " ", lower)
    rest = re.sub(rf"\b({_IDENT})\s*\(", " ", rest)          # 函数名
    rest_tokens = set(re.findall(_IDENT, rest))
    allowed_idents = (schema.all_columns | schema.table_names | cte_names
                      | defined_aliases | KEYWORDS | ALLOWED_FUNCTIONS)
    unknown_cols = sorted(rest_tokens - allowed_idents)
    if unknown_cols:
        fixable.append(f"列不在白名单内: {', '.join(unknown_cols)}")
    if fixable:
        return ValidationResult(False, errors=fixable, terminal=False)

    if re.search(r"select\s+\*", lower) or ".*" in lower:
        warnings.append("使用 SELECT *，结果列数将受上限截断")

    # 5) 资源层：LIMIT 注入/截断
    out = body
    m = re.search(r"\blimit\s+(\d+)\s*$", lower)
    m_off = re.search(r"\blimit\s+(\d+)\s+offset\s+\d+\s*$", lower)
    if m_off:
        if int(m_off.group(1)) > max_limit:
            out = re.sub(r"(?i)(\blimit\s+)\d+", rf"\g<1>{max_limit}", out, count=1)
            warnings.append(f"LIMIT 超过上限，已截断为 {max_limit}")
    elif m:
        if int(m.group(1)) > max_limit:
            out = re.sub(r"(?i)(\blimit\s+)\d+\s*$", rf"\g<1>{max_limit}", out)
            warnings.append(f"LIMIT 超过上限，已截断为 {max_limit}")
    elif re.search(r"\blimit\b", lower):
        return ValidationResult(False, terminal=False,
                                errors=["LIMIT 必须为非负整数常量且位于语句末尾"])
    else:
        out = f"{out} LIMIT {default_limit}"
        warnings.append(f"未指定 LIMIT，已自动注入 LIMIT {default_limit}")

    return ValidationResult(True, sql=out, warnings=warnings, terminal=False)
