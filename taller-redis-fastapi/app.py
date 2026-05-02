import os
from typing import List

import redis
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


load_dotenv()

REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
REDIS_DB = int(os.getenv("REDIS_DB", "0"))

r = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, db=REDIS_DB, decode_responses=True)

app = FastAPI(title="Taller Redis + FastAPI", version="1.0.0")


class ProductCreate(BaseModel):
    id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    price: float = Field(..., gt=0)
    stock: int = Field(..., ge=0)


class ProductUpdate(BaseModel):
    name: str | None = None
    price: float | None = Field(default=None, gt=0)
    stock: int | None = Field(default=None, ge=0)


def key_product(product_id: str) -> str:
    return f"product:{product_id}"


def read_product(product_id: str) -> dict | None:
    product = r.hgetall(key_product(product_id))
    if not product:
        return None

    return {
        "id": product_id,
        "name": product.get("name"),
        "price": float(product.get("price", 0)),
        "stock": int(product.get("stock", 0)),
    }


@app.on_event("startup")
def startup_check() -> None:
    try:
        r.ping()
    except redis.RedisError as exc:
        raise RuntimeError(f"No se pudo conectar a Redis: {exc}") from exc


@app.get("/")
def root() -> dict:
    return {"message": "API Redis + FastAPI activa"}


@app.post("/products", status_code=201)
def create_product(product: ProductCreate) -> dict:
    key = key_product(product.id)
    if r.exists(key):
        raise HTTPException(status_code=409, detail="El producto ya existe")

    r.hset(
        key,
        mapping={
            "name": product.name,
            "price": product.price,
            "stock": product.stock,
        },
    )

    return read_product(product.id)


@app.get("/products/{product_id}")
def get_product(product_id: str) -> dict:
    product = read_product(product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    return product


@app.get("/products")
def list_products() -> List[dict]:
    keys = sorted(r.keys("product:*"))
    products: List[dict] = []

    for key in keys:
        product_id = key.split(":", maxsplit=1)[1]
        product = read_product(product_id)
        if product:
            products.append(product)

    return products


@app.put("/products/{product_id}")
def update_product(product_id: str, update: ProductUpdate) -> dict:
    key = key_product(product_id)
    if not r.exists(key):
        raise HTTPException(status_code=404, detail="Producto no encontrado")

    update_data = {k: v for k, v in update.model_dump().items() if v is not None}
    if not update_data:
        raise HTTPException(status_code=400, detail="No hay campos para actualizar")

    r.hset(key, mapping=update_data)
    return read_product(product_id)


@app.delete("/products/{product_id}")
def delete_product(product_id: str) -> dict:
    deleted = r.delete(key_product(product_id))
    if deleted == 0:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    return {"message": "Producto eliminado"}
