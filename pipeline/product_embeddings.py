import base64
import json
import os
import subprocess
from contextlib import ExitStack
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile

from pipeline.utils.openrouter import create_client


DEFAULT_MODEL = "baai/bge-m3"
DIMENSIONS = 1024
BATCH_SIZE = 16
CACHE_PATH = Path(__file__).resolve().parents[1] / "data" / "embeddings_cache"


def query(sql: str, **variables: str) -> str:
    command = ["psql", "-X", "-qAt", "--set=ON_ERROR_STOP=1"]
    for name, value in variables.items():
        command.extend(["--set", f"{name}={value}"])
    return subprocess.run(
        command, input=sql, text=True, stdout=subprocess.PIPE, check=True,
    ).stdout.strip()


def save_cache(path: Path, cache: dict) -> None:
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary_path = Path(file.name)
        try:
            json.dump(cache, file, separators=(",", ":"), allow_nan=False)
            file.close()
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)


def embedding_model() -> str:
    return os.getenv("PRODUCT_EMBEDDING_MODEL", "").strip() or DEFAULT_MODEL


def migrate(cache_path: Path = CACHE_PATH) -> int:
    model = embedding_model()
    query(f"""
        ALTER TABLE public.products
            ADD COLUMN IF NOT EXISTS description_embedding vector({DIMENSIONS}),
            ADD COLUMN IF NOT EXISTS description_embedding_model text,
            ADD COLUMN IF NOT EXISTS description_embedding_hash text;
        UPDATE public.products
        SET description_embedding = NULL,
            description_embedding_model = NULL,
            description_embedding_hash = NULL
        WHERE nullif(btrim(description), '') IS NULL
          AND description_embedding IS NOT NULL;
    """)
    products = json.loads(query("""
        SELECT coalesce(json_agg(p ORDER BY p.product_id), '[]'::json)
        FROM (
            SELECT product_id, description, md5(description) AS description_hash,
                   CASE WHEN description_embedding_model = :'model'
                         AND description_embedding_hash = md5(description)
                        THEN description_embedding::text
                   END AS stored_embedding
            FROM public.products
            WHERE nullif(btrim(description), '') IS NOT NULL
        ) AS p;
    """, model=model))
    if not products:
        return 0

    try:
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        cache = {}
    embeddings = cache.setdefault(model, {})
    pending = []
    cache_changed = False
    for product in products:
        key = product["description_hash"]
        if product["stored_embedding"] is None:
            pending.append(product)
        elif key not in embeddings:
            embeddings[key] = json.loads(product["stored_embedding"])
            cache_changed = True
    if cache_changed:
        save_cache(cache_path, cache)

    with ExitStack() as resources:
        client = None
        for offset in range(0, len(pending), BATCH_SIZE):
            batch = pending[offset:offset + BATCH_SIZE]
            missing = {
                product["description_hash"]: product["description"]
                for product in batch
                if product["description_hash"] not in embeddings
            }
            if missing:
                if client is None:
                    client = resources.enter_context(create_client())
                result = client.embeddings.create(
                    model=model,
                    input=list(missing.values()),
                    encoding_format="float",
                )
                vectors = sorted(result.data, key=lambda item: item.index)
                if [item.index for item in vectors] != list(range(len(missing))):
                    raise ValueError("O OpenRouter retornou um lote de embeddings incompleto.")
                for key, item in zip(missing, vectors):
                    embedding = item.embedding
                    if len(embedding) != DIMENSIONS or not all(map(isfinite, embedding)):
                        raise ValueError(f"O modelo deve retornar vetores de {DIMENSIONS} dimensões.")
                    embeddings[key] = embedding
                save_cache(cache_path, cache)

            updates = [
                {
                    "product_id": product["product_id"],
                    "description_hash": product["description_hash"],
                    "embedding": json.dumps(embeddings[product["description_hash"]]),
                }
                for product in batch
            ]

            payload = base64.b64encode(json.dumps(updates).encode()).decode("ascii")
            # Base64 uses only characters that are safe inside a SQL string literal.
            query(f"""
                UPDATE public.products AS product
                SET description_embedding = batch.embedding::vector,
                    description_embedding_model = :'model',
                    description_embedding_hash = batch.description_hash
                FROM jsonb_to_recordset(
                    convert_from(decode('{payload}', 'base64'), 'UTF8')::jsonb
                ) AS batch(product_id text, description_hash text, embedding text)
                WHERE product.product_id = batch.product_id
                  AND md5(product.description) = batch.description_hash;
            """, model=model)
    return len(pending)


if __name__ == "__main__":
    print(f"Descrições de produtos processadas: {migrate()}")
