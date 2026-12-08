import re
from decimal import Decimal, ROUND_HALF_UP
from typing import TypedDict
from unicodedata import normalize

from pipeline.catalog import active_promotions, find_product


CENT = Decimal("0.01")
AMOUNT = r"R\$\s*([\d.]+,\d{2})"
MODEL_CODE = re.compile(r"\b(?=[a-z\d-]*\d)(?=[a-z\d-]*[a-z])[a-z\d]+(?:-[a-z\d]+)*\b")


class SelectedProduct(TypedDict):
    product_id: str
    name: str
    promotion_id: str | None
    price: str | None


def money(amount: Decimal) -> str:
    return "R$ " + f"{amount:,.2f}".translate(str.maketrans(".,", ",."))


def search_text(text: str) -> str:
    folded = normalize("NFKD", text.casefold()).encode("ascii", "ignore").decode("ascii")
    return " ".join(re.sub(r"[^a-z\d-]+", " ", folded).split())


def displayed_products(reply: str, rows: list[dict], previous: list[SelectedProduct]) -> list[SelectedProduct]:
    text = f" {search_text(reply)} "
    amounts = reply.replace("**", "").replace("R$ ", "R$")
    matches: dict[str, SelectedProduct] = {}
    for row in rows:
        name = search_text(row["name"])
        codes = MODEL_CODE.findall(name)
        if f" {name} " not in text and not any(f" {code} " in text for code in codes):
            continue
        key = row["product_id"]
        promotion_id = row.get("promotion_id")
        price = row.get("preco_promocional")
        if promotion_id and price is not None and money(Decimal(str(price))).replace("R$ ", "R$") in amounts:
            matches[key] = {
                "product_id": key, "name": row["name"], "promotion_id": promotion_id, "price": str(price),
            }
        elif "promotion_id" not in row and key not in matches:
            matches[key] = {
                "product_id": key, "name": row["name"], "promotion_id": None,
                "price": str(row["price_brl"]) if row.get("price_brl") is not None else None,
            }

    if not matches:
        return previous
    previous_by_id = {item["product_id"]: item for item in previous}
    for key, match in matches.items():
        stored = previous_by_id.get(key)
        if stored and stored["promotion_id"] and not match["promotion_id"]:
            matches[key] = stored
    if matches.keys() <= previous_by_id.keys():
        return [matches.get(item["product_id"], item) for item in previous]
    return list(matches.values())[:5]


def shipping_price(subtotal: Decimal, region: str, manual: str) -> tuple[Decimal | None, str | None, str]:
    if region != "metropolitana":
        return None, None, "Informe se a entrega é na região metropolitana de Campo Grande." if not region else (
            "O frete fora da região metropolitana exige cotação pelo CEP e dados do produto."
        )

    local = manual.split("### 5.2", 1)[0]
    free = re.search(r"Frete gr[aá]tis para pedidos acima de " + AMOUNT, local, re.IGNORECASE)
    paid = re.search(r"pedidos abaixo de " + AMOUNT + r", taxa fixa de " + AMOUNT, local, re.IGNORECASE)
    lead_time = re.search(r"Prazo de entrega:\s*([^\n.]+)", local, re.IGNORECASE)
    if not free or not paid:
        return None, None, "O manual não permite confirmar o valor do frete."

    threshold = Decimal(free[1].replace(".", "").replace(",", "."))
    paid_threshold = Decimal(paid[1].replace(".", "").replace(",", "."))
    fee = Decimal(paid[2].replace(".", "").replace(",", "."))
    if threshold != paid_threshold or subtotal == threshold:
        return None, None, f"O manual não define o frete para um subtotal de {money(subtotal)}."
    return Decimal(0) if subtotal > threshold else fee, lead_time[1] if lead_time else None, ""


def simulate_purchase(
    produto_ids: list[str], selecao: str, regiao: str, pix: bool, *,
    selected: list[SelectedProduct], shipping_manual: str, promotion_manual: str,
) -> dict:
    previous = {item["product_id"]: item for item in selected}
    ids = list(dict.fromkeys(produto_ids or list(previous)))
    if not ids:
        return {"aviso": "Quais produtos você quer incluir na compra?"}

    pix_rule = re.search(r"desconto de PIX \((\d+(?:,\d+)?)%\) não se aplica sobre preços já promocionais",
                         promotion_manual, re.IGNORECASE)
    pix_percent = Decimal(pix_rule[1].replace(",", ".")) if pix and pix_rule else Decimal(0)
    items = []
    unavailable = []
    for product_id in ids:
        product = next((row for row in find_product(product_id) if row["product_id"] == product_id), None)
        if not product or product["status"] != "active" or not (product.get("stock_quantity") or 0) > 0:
            unavailable.append(product["name"] if product else f"produto {product_id}")
            continue
        if product.get("price_brl") is None:
            unavailable.append(product["name"])
            continue

        prior = previous.get(product_id)
        offers = [row for row in active_promotions(product_id, "", True) if row.get("preco_promocional") is not None]
        offer = next((row for row in offers if prior and row["promotion_id"] == prior["promotion_id"]), None)
        if offer is None and offers:
            offer = min(offers, key=lambda row: Decimal(str(row["preco_promocional"])))
        original = Decimal(str(offer["preco_original"] if offer else product["price_brl"]))
        price = Decimal(str(offer["preco_promocional"])) if offer else original
        promotion_id = offer["promotion_id"] if offer else None
        changed = bool(prior and prior["promotion_id"] and (
            prior["promotion_id"] != promotion_id or prior["price"] is None or Decimal(prior["price"]) != price
        ))
        value = (price * (1 - pix_percent / 100)).quantize(CENT, rounding=ROUND_HALF_UP) if not offer else price
        items.append({
            "produto": product["name"], "produto_id": product_id, "preco_original": str(original),
            "preco_unitario": str(value), "promocao_id": promotion_id, "oferta_anterior_mudou": changed,
            "desconto_promocional_percentual": offer["desconto_percentual"] if offer else None,
            "pix_aplicado": bool(pix_percent and not offer),
        })

    if unavailable:
        return {"aviso": "Não consegui confirmar preço e estoque de " + ", ".join(unavailable) + "."}
    if selecao == "mais_barato":
        items = [min(items, key=lambda item: Decimal(item["preco_unitario"]))]

    subtotal = sum(Decimal(item["preco_unitario"]) for item in items)
    shipping, lead_time, notice = shipping_price(subtotal, regiao, shipping_manual)
    if pix and not pix_rule:
        pix_notice = "Não consegui confirmar a regra de desconto no Pix."
    elif pix and any(item["promocao_id"] for item in items):
        pix_notice = "O desconto do Pix não acumula com os preços promocionais."
    else:
        pix_notice = ""
    return {
        "itens": items, "subtotal": str(subtotal),
        "frete": str(shipping) if shipping is not None else None,
        "prazo_estimado": lead_time, "aviso_frete": notice, "aviso_pix": pix_notice,
        "total": str(subtotal + shipping) if shipping is not None and (not pix or pix_rule) else None,
    }


def render_quote(quote: dict) -> str:
    if "aviso" in quote:
        return quote["aviso"]

    lines = []
    for item in quote["itens"]:
        price = money(Decimal(item["preco_unitario"]))
        original = money(Decimal(item["preco_original"]))
        promotion = item["desconto_promocional_percentual"]
        if promotion is not None:
            price = f"de {original} por **{price}** ({promotion}% de desconto)"
        elif item["pix_aplicado"]:
            price = f"**{price}** no Pix"
        lines.append(f"- {item['produto']}: {price}.")
        if item["oferta_anterior_mudou"]:
            lines.append("  A oferta apresentada antes mudou; este é o valor atual.")

    if quote["frete"] is not None:
        shipping = Decimal(quote["frete"])
        lines.append("Frete grátis." if not shipping else f"Frete: {money(shipping)}.")
    if quote["total"] is not None:
        lines.append(f"**Total: {money(Decimal(quote['total']))}.**")
    elif len(quote["itens"]) > 1:
        lines.append(f"Subtotal dos produtos: {money(Decimal(quote['subtotal']))}.")
    if quote["prazo_estimado"]:
        lines.append(f"Prazo estimado: {quote['prazo_estimado']}.")
    lines.extend(quote[key] for key in ("aviso_frete", "aviso_pix") if quote[key])
    return "\n".join(lines)
