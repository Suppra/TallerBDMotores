import os
from datetime import datetime, timezone
from decimal import Decimal
from typing import List

from cassandra.cluster import Cluster, Session
from cassandra.query import SimpleStatement
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


load_dotenv()

CASSANDRA_HOST = os.getenv("CASSANDRA_HOST", "127.0.0.1")
CASSANDRA_PORT = int(os.getenv("CASSANDRA_PORT", "9042"))
CASSANDRA_KEYSPACE = os.getenv("CASSANDRA_KEYSPACE", "taller_cassandra")

cluster: Cluster | None = None
session: Session | None = None

app = FastAPI(title="Taller Cassandra + FastAPI", version="1.0.0")


class OrderCreate(BaseModel):
    user_id: str = Field(..., min_length=1)
    order_id: str = Field(..., min_length=1)
    product: str = Field(..., min_length=1)
    amount: float = Field(..., gt=0)
    status: str = Field(default="creada", min_length=1)


def serialize_order(row) -> dict:
    created_at = row.created_at
    if isinstance(created_at, datetime):
        created_at = created_at.astimezone(timezone.utc).isoformat()

    amount = row.amount
    if isinstance(amount, Decimal):
        amount = float(amount)

    return {
        "user_id": row.user_id,
        "order_id": row.order_id,
        "product": row.product,
        "amount": amount,
        "status": row.status,
        "created_at": created_at,
    }


@app.on_event("startup")
def startup() -> None:
    global cluster
    global session

    try:
        cluster = Cluster([CASSANDRA_HOST], port=CASSANDRA_PORT)
        session = cluster.connect()

        session.execute(
            """
            CREATE KEYSPACE IF NOT EXISTS taller_cassandra
            WITH replication = {'class':'NetworkTopologyStrategy', 'DC1':3}
            """
        )
        session.set_keyspace(CASSANDRA_KEYSPACE)

        session.execute(
            """
            CREATE TABLE IF NOT EXISTS orders_by_user (
                user_id text,
                order_id text,
                product text,
                amount decimal,
                status text,
                created_at timestamp,
                PRIMARY KEY (user_id, order_id)
            )
            """
        )
    except Exception as exc:
        raise RuntimeError(f"No se pudo conectar/configurar Cassandra: {exc}") from exc


@app.on_event("shutdown")
def shutdown() -> None:
    if cluster is not None:
        cluster.shutdown()


@app.get("/")
def root() -> dict:
    return {"message": "API Cassandra + FastAPI activa"}


@app.post("/orders", status_code=201)
def create_order(order: OrderCreate) -> dict:
    assert session is not None

    check_stmt = SimpleStatement(
        "SELECT user_id, order_id FROM orders_by_user WHERE user_id=%s AND order_id=%s"
    )
    existing = session.execute(check_stmt, (order.user_id, order.order_id)).one()
    if existing:
        raise HTTPException(status_code=409, detail="La orden ya existe para ese usuario")

    insert_stmt = SimpleStatement(
        """
        INSERT INTO orders_by_user (user_id, order_id, product, amount, status, created_at)
        VALUES (%s, %s, %s, %s, %s, toTimestamp(now()))
        """
    )
    session.execute(
        insert_stmt,
        (
            order.user_id,
            order.order_id,
            order.product,
            Decimal(str(order.amount)),
            order.status,
        ),
    )

    get_stmt = SimpleStatement(
        "SELECT * FROM orders_by_user WHERE user_id=%s AND order_id=%s"
    )
    created = session.execute(get_stmt, (order.user_id, order.order_id)).one()
    return serialize_order(created)


@app.get("/orders/user/{user_id}")
def get_orders_by_user(user_id: str) -> List[dict]:
    assert session is not None

    stmt = SimpleStatement("SELECT * FROM orders_by_user WHERE user_id=%s")
    rows = session.execute(stmt, (user_id,))
    orders = [serialize_order(row) for row in rows]

    if not orders:
        raise HTTPException(status_code=404, detail="No hay ordenes para ese usuario")

    return orders
