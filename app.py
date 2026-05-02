import os
from datetime import datetime, timezone
from typing import List

from bson import ObjectId
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from pymongo import MongoClient
from pymongo.errors import ServerSelectionTimeoutError


MONGODB_URL = os.getenv(
    "MONGODB_URL",
    "mongodb://localhost:27018/?replicaSet=rs0&directConnection=true",
)

client = MongoClient(MONGODB_URL, serverSelectionTimeoutMS=5000)
db = client["taller_mongodb"]
orders_collection = db["orders"]

app = FastAPI(title="Taller MongoDB + FastAPI", version="1.0.0")


class ShippingInfo(BaseModel):
    address: str
    city: str
    country: str


class OrderItem(BaseModel):
    product: str = Field(..., min_length=1)
    quantity: int = Field(..., ge=1)
    price: float = Field(..., gt=0)


class OrderCreate(BaseModel):
    customer: str = Field(..., min_length=1)
    items: List[OrderItem] = Field(..., min_length=1)
    status: str = Field(default="pendiente")
    shipping: ShippingInfo


class OrderUpdate(BaseModel):
    customer: str | None = None
    items: List[OrderItem] | None = None
    status: str | None = None
    shipping: ShippingInfo | None = None


def to_object_id(order_id: str) -> ObjectId:
    if not ObjectId.is_valid(order_id):
        raise HTTPException(status_code=400, detail="ID invalido")
    return ObjectId(order_id)


def serialize_order(order: dict) -> dict:
    order["_id"] = str(order["_id"])
    return order


def calculate_total(items: List[OrderItem]) -> float:
    return round(sum(item.quantity * item.price for item in items), 2)


@app.on_event("startup")
def startup_check() -> None:
    try:
        client.admin.command("ping")
        orders_collection.create_index("customer")
        orders_collection.create_index("created_at")
    except ServerSelectionTimeoutError as exc:
        raise RuntimeError(f"No se pudo conectar a MongoDB: {exc}") from exc


@app.get("/")
def root() -> dict:
    return {"message": "API MongoDB + FastAPI activa"}


@app.post("/orders", status_code=201)
def create_order(order: OrderCreate) -> dict:
    payload = order.model_dump()
    payload["total"] = calculate_total(order.items)
    payload["created_at"] = datetime.now(timezone.utc)

    result = orders_collection.insert_one(payload)
    created = orders_collection.find_one({"_id": result.inserted_id})
    return serialize_order(created)


@app.get("/orders")
def list_orders() -> List[dict]:
    orders = orders_collection.find().sort("created_at", -1)
    return [serialize_order(order) for order in orders]


@app.get("/orders/{order_id}")
def get_order(order_id: str) -> dict:
    oid = to_object_id(order_id)
    order = orders_collection.find_one({"_id": oid})
    if not order:
        raise HTTPException(status_code=404, detail="Orden no encontrada")
    return serialize_order(order)


@app.put("/orders/{order_id}")
def update_order(order_id: str, order_update: OrderUpdate) -> dict:
    oid = to_object_id(order_id)
    update_data = {k: v for k, v in order_update.model_dump().items() if v is not None}

    if not update_data:
        raise HTTPException(status_code=400, detail="No hay datos para actualizar")

    if "items" in update_data:
        parsed_items = [OrderItem(**item) for item in update_data["items"]]
        update_data["total"] = calculate_total(parsed_items)

    update_data["updated_at"] = datetime.now(timezone.utc)

    result = orders_collection.update_one({"_id": oid}, {"$set": update_data})
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Orden no encontrada")

    updated = orders_collection.find_one({"_id": oid})
    return serialize_order(updated)


@app.delete("/orders/{order_id}")
def delete_order(order_id: str) -> dict:
    oid = to_object_id(order_id)
    result = orders_collection.delete_one({"_id": oid})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Orden no encontrada")
    return {"message": "Orden eliminada"}


@app.get("/reports/sales-by-customer")
def sales_by_customer() -> List[dict]:
    pipeline = [
        {
            "$group": {
                "_id": "$customer",
                "total_sales": {"$sum": "$total"},
                "orders_count": {"$sum": 1},
            }
        },
        {"$sort": {"total_sales": -1}},
    ]

    results = list(orders_collection.aggregate(pipeline))
    return [
        {
            "customer": item["_id"],
            "total_sales": round(item["total_sales"], 2),
            "orders_count": item["orders_count"],
        }
        for item in results
    ]
