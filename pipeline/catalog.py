import json
from math import isfinite

from pipeline.product_embeddings import DIMENSIONS, embedding_model, query
from pipeline.utils.openrouter import create_client


PRODUCTS = """
    SELECT p.product_id, p.name, p.category_id, c.name AS category, p.description, p.status,
           CASE WHEN pg_input_is_valid(p.price_brl, 'numeric')
                THEN p.price_brl::numeric END AS price_brl,
           CASE WHEN pg_input_is_valid(p.stock_quantity, 'integer')
                THEN p.stock_quantity::integer END AS stock_quantity,
           CASE WHEN pg_input_is_valid(p.specs, 'jsonb')
                THEN p.specs::jsonb END AS specs
    FROM public.products AS p
    LEFT JOIN public.categories AS c USING (category_id)
"""


CATEGORY_FILTER = """(:'category' = '' OR lower(catalog.category) = lower(:'category')
                      OR catalog.category_id = :'category')"""
CATALOG_FILTER = f"""
    lower(catalog.status) = 'active'
    AND {CATEGORY_FILTER}
    AND (NULLIF(:'max_price', '') IS NULL
         OR catalog.price_brl <= NULLIF(:'max_price', '')::numeric)
    AND (NOT :'in_stock'::boolean OR catalog.stock_quantity > 0)
    AND NOT EXISTS (
        SELECT 1
        FROM jsonb_each_text(:'specs'::jsonb) AS requested(key, value)
        WHERE lower(btrim(catalog.specs ->> requested.key))
              IS DISTINCT FROM lower(btrim(requested.value))
    )
"""
CATALOG_ORDER = {
    "menor_preco": "price_brl ASC NULLS LAST, product_id",
    "maior_preco": "price_brl DESC NULLS LAST, product_id",
    "nome": "lower(name), product_id",
}


def catalog_params(
    categoria: str, preco_maximo: float | None, somente_em_estoque: bool,
    specs: dict[str, str | int | bool],
) -> dict[str, str]:
    filters = {
        key.strip().lower(): ("yes" if value else "no") if isinstance(value, bool) else str(value)
        for key, value in specs.items()
    }
    return {
        "category": categoria.strip(),
        "max_price": "" if preco_maximo is None else str(preco_maximo),
        "in_stock": str(somente_em_estoque),
        "specs": json.dumps(filters),
    }


def search_products(
    consulta: str, categoria: str, preco_maximo: float | None,
    somente_em_estoque: bool, specs: dict[str, str | int | bool],
) -> list[dict]:
    model = embedding_model()
    with create_client() as client:
        result = client.embeddings.create(model=model, input=consulta, encoding_format="float")
    if not result.data:
        raise RuntimeError("O OpenRouter não retornou o embedding da consulta.")
    vector = result.data[0].embedding
    if len(vector) != DIMENSIONS or not all(map(isfinite, vector)) or not any(vector):
        raise RuntimeError("O embedding da consulta é inválido.")

    return json.loads(query(f"""
        WITH catalog AS ({PRODUCTS}), matches AS (
            SELECT catalog.*, p.description_embedding <=> :'embedding'::vector AS distance
            FROM catalog JOIN public.products AS p USING (product_id)
            WHERE {CATALOG_FILTER}
              AND p.description_embedding IS NOT NULL
              AND p.description_embedding_model = :'model'
              AND p.description_embedding_hash = md5(p.description)
            ORDER BY distance, catalog.product_id LIMIT 5
        )
        SELECT coalesce(json_agg(to_jsonb(matches) - 'distance' ORDER BY distance, product_id),
                        '[]'::json) FROM matches;
    """, embedding=json.dumps(vector), model=model,
        **catalog_params(categoria, preco_maximo, somente_em_estoque, specs)))


def list_catalog(
    categoria: str, preco_maximo: float | None, somente_em_estoque: bool,
    specs: dict[str, str | int | bool], ordem: str, pagina: int, por_pagina: int,
) -> dict:
    order = CATALOG_ORDER[ordem]
    return json.loads(query(f"""
        WITH catalog AS ({PRODUCTS}), matches AS (
            SELECT * FROM catalog WHERE {CATALOG_FILTER}
        ), page AS (
            SELECT *, row_number() OVER (ORDER BY {order}) AS position
            FROM matches ORDER BY {order}
            LIMIT :'page_size'::integer OFFSET (:'page'::integer - 1) * :'page_size'::integer
        )
        SELECT json_build_object(
            'total', (SELECT count(*) FROM matches),
            'pagina', :'page'::integer,
            'por_pagina', :'page_size'::integer,
            'produtos', coalesce(
                (SELECT json_agg(to_jsonb(page) - 'position' ORDER BY position) FROM page),
                '[]'::json
            )
        );
    """, page=str(pagina), page_size=str(por_pagina),
        **catalog_params(categoria, preco_maximo, somente_em_estoque, specs)))


def catalog_options(categoria: str, especificacao: str) -> dict:
    return json.loads(query(f"""
        WITH catalog AS ({PRODUCTS}), eligible AS (
            SELECT * FROM catalog
            WHERE lower(status) = 'active' AND {CATEGORY_FILTER}
        ), categories AS (
            SELECT c.category_id, c.name, c.description,
                   count(eligible.product_id) AS produtos,
                   count(*) FILTER (WHERE eligible.stock_quantity > 0) AS produtos_em_estoque
            FROM public.categories AS c
            LEFT JOIN eligible USING (category_id)
            WHERE :'category' = '' OR c.category_id = :'category'
               OR lower(c.name) = lower(:'category')
            GROUP BY c.category_id, c.name, c.description
        ), options AS (
            SELECT spec.key, json_agg(DISTINCT spec.value ORDER BY spec.value) AS valores
            FROM eligible
            CROSS JOIN LATERAL jsonb_each_text(
                CASE WHEN jsonb_typeof(eligible.specs) = 'object' THEN eligible.specs
                     ELSE '{{}}'::jsonb END
            ) AS spec
            WHERE :'spec' = '' OR spec.key = :'spec'
            GROUP BY spec.key
        )
        SELECT json_build_object(
            'categorias', coalesce((SELECT json_agg(categories ORDER BY name) FROM categories), '[]'::json),
            'specs', coalesce((SELECT json_object_agg(key, valores) FROM options), '{{}}'::json)
        );
    """, category=categoria.strip(), spec=especificacao.strip().lower()))


def find_product(nome_ou_id: str) -> list[dict]:
    return json.loads(query(f"""
        WITH catalog AS ({PRODUCTS}), matches AS (
            SELECT * FROM catalog
            WHERE product_id = :'term' OR strpos(lower(name), lower(:'term')) > 0
            ORDER BY (product_id = :'term' OR lower(name) = lower(:'term')) DESC, product_id
            LIMIT 5
        )
        SELECT coalesce(json_agg(matches), '[]'::json) FROM matches;
    """, term=nome_ou_id.strip()))


def active_promotions(produto_id: str, categoria: str, somente_em_estoque: bool) -> list[dict]:
    return json.loads(query(f"""
        WITH catalog AS ({PRODUCTS}), offers AS (
            SELECT promo.promotion_id, catalog.product_id, catalog.name, catalog.category,
                   catalog.stock_quantity, catalog.price_brl AS preco_original,
                   promo.description AS descricao_promocao,
                   CASE WHEN pg_input_is_valid(promo.discount_percent, 'numeric')
                        THEN promo.discount_percent::numeric END AS desconto_percentual
            FROM public.promotions AS promo JOIN catalog USING (product_id)
            WHERE lower(promo.is_active) IN ('1', 'true') AND lower(catalog.status) = 'active'
              AND (:'product_id' = '' OR catalog.product_id = :'product_id')
              AND {CATEGORY_FILTER}
              AND (NOT :'in_stock'::boolean OR catalog.stock_quantity > 0)
        ), priced AS (
            SELECT *, CASE WHEN desconto_percentual BETWEEN 0 AND 100
                           THEN round(preco_original * (1 - desconto_percentual / 100), 2)
                      END AS preco_promocional
            FROM offers ORDER BY promotion_id LIMIT 10
        )
        SELECT coalesce(json_agg(priced ORDER BY promotion_id), '[]'::json) FROM priced;
    """, product_id=produto_id.strip(), category=categoria.strip(),
        in_stock=str(somente_em_estoque)))
