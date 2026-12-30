"""Schema 自省：表/列/类型/主键/外键/行数/示例值，并生成给 LLM 的上下文。"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Column:
    name: str
    type: str
    pk: bool = False
    notnull: bool = False


@dataclass
class ForeignKey:
    column: str
    ref_table: str
    ref_column: str


@dataclass
class Table:
    name: str
    columns: list[Column] = field(default_factory=list)
    foreign_keys: list[ForeignKey] = field(default_factory=list)
    row_count: int = 0
    samples: dict[str, list] = field(default_factory=dict)  # 列 -> 示例值（枚举型列）

    @property
    def column_names(self) -> set[str]:
        return {c.name for c in self.columns}


@dataclass
class Schema:
    tables: dict[str, Table]

    @property
    def table_names(self) -> set[str]:
        return set(self.tables)

    @property
    def all_columns(self) -> set[str]:
        out: set[str] = set()
        for t in self.tables.values():
            out |= t.column_names
        return out

    def to_llm_context(self) -> str:
        """生成给 LLM 的 schema 上下文（含口径说明与枚举示例值）。"""
        lines = ["数据库为 SQLite，包含以下表（示例数据为虚构数据）："]
        for t in self.tables.values():
            cols = ", ".join(
                f"{c.name} {c.type}" + (" PK" if c.pk else "") for c in t.columns)
            lines.append(f"- {t.name}({cols})，约 {t.row_count} 行")
            for fk in t.foreign_keys:
                lines.append(f"  外键: {t.name}.{fk.column} -> {fk.ref_table}.{fk.ref_column}")
            for col, vals in t.samples.items():
                lines.append(f"  {t.name}.{col} 取值示例: {vals}")
        lines.append(
            "业务口径: 销售额默认统计 status IN ('completed','shipped') 的订单；"
            "订单金额为 orders.total_amount；商品销售额为 order_items.quantity*unit_price；"
            "日期为 ISO 文本 YYYY-MM-DD，可用 strftime('%Y-%m', order_date) 按月分组。")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {"tables": [
            {"name": t.name, "row_count": t.row_count,
             "columns": [{"name": c.name, "type": c.type, "pk": c.pk} for c in t.columns],
             "foreign_keys": [vars(fk) for fk in t.foreign_keys],
             "samples": t.samples}
            for t in self.tables.values()]}


def introspect(db_path: str | Path) -> Schema:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        tables: dict[str, Table] = {}
        for name in names:
            cols = [Column(name=r[1], type=r[2] or "TEXT", pk=bool(r[5]), notnull=bool(r[3]))
                    for r in conn.execute(f'PRAGMA table_info("{name}")')]
            fks = [ForeignKey(column=r[3], ref_table=r[2], ref_column=r[4])
                   for r in conn.execute(f'PRAGMA foreign_key_list("{name}")')]
            count = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            samples: dict[str, list] = {}
            for c in cols:
                if c.type.upper().startswith(("TEXT", "VARCHAR")) and not c.pk:
                    vals = [r[0] for r in conn.execute(
                        f'SELECT DISTINCT "{c.name}" FROM "{name}" '
                        f'WHERE "{c.name}" IS NOT NULL LIMIT 8')]
                    if 0 < len(vals) <= 8:
                        samples[c.name] = vals
            tables[name] = Table(name=name, columns=cols, foreign_keys=fks,
                                 row_count=count, samples=samples)
        return Schema(tables=tables)
    finally:
        conn.close()
