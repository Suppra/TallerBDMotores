import os
from typing import List, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from py2neo import Graph, Node, Relationship
from py2neo.matching import NodeMatcher


load_dotenv()

NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7689")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "password")

graph = Graph(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
matcher = NodeMatcher(graph)

app = FastAPI(title="Taller Neo4j + FastAPI", version="1.0.0")


class PersonCreate(BaseModel):
    name: str = Field(..., min_length=1)
    age: int = Field(..., ge=0)
    city: str = Field(..., min_length=1)


class PersonUpdate(BaseModel):
    age: Optional[int] = Field(default=None, ge=0)
    city: Optional[str] = None


class KnowsCreate(BaseModel):
    source_name: str = Field(..., min_length=1)
    target_name: str = Field(..., min_length=1)
    since: int = Field(..., ge=1900, le=2100)


def person_to_dict(node: Node) -> dict:
    return {
        "name": node.get("name"),
        "age": node.get("age"),
        "city": node.get("city"),
    }


@app.on_event("startup")
def startup_check() -> None:
    try:
        graph.run("RETURN 1 AS ok").data()
    except Exception as exc:
        raise RuntimeError(f"No se pudo conectar a Neo4j: {exc}") from exc


@app.get("/")
def root() -> dict:
    return {"message": "API Neo4j + FastAPI activa"}


@app.post("/people", status_code=201)
def create_person(person: PersonCreate) -> dict:
    existing = matcher.match("Person", name=person.name).first()
    if existing:
        raise HTTPException(status_code=409, detail="La persona ya existe")

    node = Node("Person", name=person.name, age=person.age, city=person.city)
    graph.create(node)
    return person_to_dict(node)


@app.get("/people")
def list_people() -> List[dict]:
    nodes = list(matcher.match("Person").order_by("_.name"))
    return [person_to_dict(node) for node in nodes]


@app.get("/people/{name}")
def get_person(name: str) -> dict:
    node = matcher.match("Person", name=name).first()
    if not node:
        raise HTTPException(status_code=404, detail="Persona no encontrada")
    return person_to_dict(node)


@app.put("/people/{name}")
def update_person(name: str, update: PersonUpdate) -> dict:
    node = matcher.match("Person", name=name).first()
    if not node:
        raise HTTPException(status_code=404, detail="Persona no encontrada")

    if update.age is None and update.city is None:
        raise HTTPException(status_code=400, detail="No hay campos para actualizar")

    if update.age is not None:
        node["age"] = update.age
    if update.city is not None:
        node["city"] = update.city

    graph.push(node)
    return person_to_dict(node)


@app.delete("/people/{name}")
def delete_person(name: str) -> dict:
    node = matcher.match("Person", name=name).first()
    if not node:
        raise HTTPException(status_code=404, detail="Persona no encontrada")

    graph.separate(node)
    graph.delete(node)
    return {"message": "Persona eliminada"}


@app.post("/relationships/knows", status_code=201)
def create_knows(payload: KnowsCreate) -> dict:
    source = matcher.match("Person", name=payload.source_name).first()
    target = matcher.match("Person", name=payload.target_name).first()

    if not source or not target:
        raise HTTPException(status_code=404, detail="Persona origen o destino no encontrada")

    relation = Relationship.type("KNOWS")(source, target, since=payload.since)
    graph.merge(relation)

    return {
        "source": payload.source_name,
        "target": payload.target_name,
        "since": payload.since,
        "type": "KNOWS",
    }


@app.get("/relationships/knows")
def list_knows() -> List[dict]:
    query = """
    MATCH (a:Person)-[r:KNOWS]->(b:Person)
    RETURN a.name AS source, b.name AS target, r.since AS since
    ORDER BY source, target
    """
    return graph.run(query).data()
