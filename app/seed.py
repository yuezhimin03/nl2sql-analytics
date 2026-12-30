"""虚构示例业务库：种子数据生成器。

⚠️ 本模块生成的全部数据均为程序虚构（随机种子固定、可复现），
不对应任何真实公司、客户或交易，仅用于本地演示与评测。
"""
from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

DDL = """
CREATE TABLE customers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    region TEXT NOT NULL,
    segment TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE products (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    price REAL NOT NULL,
    cost REAL NOT NULL
);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    order_date TEXT NOT NULL,
    status TEXT NOT NULL,
    channel TEXT NOT NULL,
    total_amount REAL NOT NULL
);
CREATE TABLE order_items (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL,
    unit_price REAL NOT NULL
);
CREATE INDEX idx_orders_customer ON orders(customer_id);
CREATE INDEX idx_orders_date ON orders(order_date);
CREATE INDEX idx_items_order ON order_items(order_id);
CREATE INDEX idx_items_product ON order_items(product_id);
"""

REGIONS = ["华东", "华南", "华北", "西南", "华中"]
SEGMENTS = ["个人", "中小企业", "大客户"]
CHANNELS = ["官网", "小程序", "第三方平台", "线下门店"]
STATUSES = ["completed", "shipped", "pending", "cancelled", "returned"]
STATUS_WEIGHTS = [0.62, 0.16, 0.09, 0.08, 0.05]

_CATALOG = [
    ("无线耳机", "数码", 299), ("机械键盘", "数码", 459), ("便携音箱", "数码", 199),
    ("智能手表", "数码", 899), ("平板电脑", "数码", 2199), ("电竞鼠标", "数码", 249),
    ("纯棉T恤", "服饰", 99), ("休闲外套", "服饰", 349), ("运动鞋", "服饰", 499),
    ("牛仔裤", "服饰", 259), ("连衣裙", "服饰", 399), ("羽绒服", "服饰", 799),
    ("保温杯", "家居", 79), ("台灯", "家居", 129), ("四件套", "家居", 299),
    ("收纳箱", "家居", 59), ("空气净化器", "家居", 1299), ("电热水壶", "家居", 159),
    ("坚果礼盒", "食品", 149), ("咖啡豆", "食品", 89), ("蜂蜜", "食品", 69),
    ("茶叶礼盒", "食品", 199), ("巧克力", "食品", 59), ("橄榄油", "食品", 119),
]


def build_demo_db(path: str | Path, *, seed: int = 42, n_customers: int = 80,
                  n_orders: int = 600, overwrite: bool = True) -> Path:
    """生成虚构电商库。固定随机种子保证评测可复现。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if overwrite and path.exists():
        path.unlink()
    rng = random.Random(seed)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(DDL)
        customers = []
        base = date(2024, 6, 1)
        for i in range(1, n_customers + 1):
            created = base + timedelta(days=rng.randrange(0, 540))
            customers.append((i, f"虚构客户{i:03d}", rng.choice(REGIONS),
                              rng.choices(SEGMENTS, weights=[0.6, 0.3, 0.1])[0],
                              created.isoformat()))
        conn.executemany("INSERT INTO customers VALUES (?,?,?,?,?)", customers)

        products = []
        for i, (name, cat, price) in enumerate(_CATALOG, start=1):
            products.append((i, name, cat, float(price), round(price * rng.uniform(0.45, 0.7), 2)))
        conn.executemany("INSERT INTO products VALUES (?,?,?,?,?)", products)
        price_of = {p[0]: p[3] for p in products}

        orders, items, item_id = [], [], 1
        start = date(2025, 1, 1)
        for oid in range(1, n_orders + 1):
            cid = rng.randint(1, n_customers)
            odate = start + timedelta(days=rng.randrange(0, 365))
            status = rng.choices(STATUSES, weights=STATUS_WEIGHTS)[0]
            channel = rng.choice(CHANNELS)
            total = 0.0
            for pid in rng.sample(range(1, len(products) + 1), rng.randint(1, 3)):
                qty = rng.randint(1, 4)
                unit = round(price_of[pid] * rng.uniform(0.85, 1.0), 2)
                items.append((item_id, oid, pid, qty, unit))
                item_id += 1
                total += qty * unit
            orders.append((oid, cid, odate.isoformat(), status, channel, round(total, 2)))
        conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?)", orders)
        conn.executemany("INSERT INTO order_items VALUES (?,?,?,?,?)", items)
        conn.commit()
    finally:
        conn.close()
    return path


def ensure_demo_db(path: str | Path) -> Path:
    path = Path(path)
    if not path.exists():
        build_demo_db(path)
    return path
