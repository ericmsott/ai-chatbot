import json
from datetime import date

from pipeline.product_embeddings import query


def customer_orders(customer_id: str, pedido_id: str = "") -> dict:
    result = json.loads(query("""
        SELECT json_build_object(
            'data_consulta', (CURRENT_TIMESTAMP AT TIME ZONE 'America/Campo_Grande')::date,
            'pedidos', coalesce((
                SELECT json_agg(p ORDER BY p.order_date DESC NULLS LAST, p.order_id)
                FROM (
                    SELECT o.order_id, o.order_date, o.status, o.estimated_delivery,
                           CASE WHEN :'order_id' <> '' THEN nullif(o.tracking_code, '') END
                               AS tracking_code,
                           CASE WHEN :'order_id' <> '' THEN nullif(o.total_brl, '') END AS total_brl,
                           CASE WHEN :'order_id' <> '' THEN nullif(o.payment_method, '') END
                               AS payment_method,
                           coalesce((
                               SELECT json_agg(json_build_object(
                                   'produto', coalesce(p.name, i.product_id),
                                   'quantidade', i.quantity
                               ) ORDER BY i.product_id)
                               FROM public.order_items AS i
                               LEFT JOIN public.products AS p USING (product_id)
                               WHERE i.order_id = o.order_id
                           ), '[]'::json) AS itens
                    FROM public.orders AS o
                    WHERE o.customer_id = :'customer_id'
                      AND (:'order_id' = '' OR o.order_id = :'order_id')
                ) AS p
            ), '[]'::json)
        );
    """, customer_id=customer_id, order_id=pedido_id))
    today = date.fromisoformat(result["data_consulta"])
    for order in result["pedidos"]:
        status = order["status"]
        order["dias_restantes"] = None
        if status in {"delivered", "cancelled"}:
            order["situacao_previsao"] = "entregue" if status == "delivered" else "cancelado"
            continue
        try:
            delivery = date.fromisoformat(order["estimated_delivery"] or "")
        except ValueError:
            order["situacao_previsao"] = "sem_previsao"
            continue
        remaining = (delivery - today).days
        order["situacao_previsao"] = "previsao_vencida" if remaining < 0 else "previsto"
        if remaining >= 0:
            order["dias_restantes"] = remaining
    return result


def customer_profile(customer_id: str) -> dict | None:
    return json.loads(query("""
        SELECT coalesce((
            SELECT json_build_object(
                'nome', name,
                'cidade', city,
                'email_mascarado', CASE WHEN strpos(email, '@') > 1
                    THEN left(email, 1) || '***@' || split_part(email, '@', 2) END,
                'telefone_mascarado', CASE WHEN length(phone_digits) >= 4
                    THEN '***' || right(phone_digits, 4) END
            )
            FROM (
                SELECT name, city, email, regexp_replace(phone, '[^0-9]', '', 'g') AS phone_digits
                FROM public.customers WHERE customer_id = :'customer_id' LIMIT 1
            ) AS customer
        ), 'null'::json);
    """, customer_id=customer_id))
