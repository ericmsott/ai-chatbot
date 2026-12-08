import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from openai.types.chat import ChatCompletionMessage

from pipeline.graph import graph
from pipeline.grounding import refund_and_return_freight
from pipeline.shopping import SelectedProduct, simulate_purchase
from pipeline.tools import TOOLS, read_manual


OHANA = {"product_id": "121", "name": "Ohana CK-20 Concert Natural",
         "price_brl": 549, "status": "active", "stock_quantity": 6}
KALANI = {"product_id": "127", "name": "Kalani KAL-700T Tenor Natural",
          "price_brl": 359, "status": "active", "stock_quantity": 11}
OFFERS = [
    {"product_id": "121", "promotion_id": "14", "name": OHANA["name"],
     "preco_original": 549, "preco_promocional": 439.20, "desconto_percentual": 20},
    {"product_id": "127", "promotion_id": "12", "name": KALANI["name"],
     "preco_original": 359, "preco_promocional": 323.10, "desconto_percentual": 10},
]


def products(product_id):
    return [row for row in (OHANA, KALANI) if row["product_id"] == product_id]


def offers(produto_id, categoria, somente_em_estoque):
    return [offer for offer in OFFERS if not produto_id or produto_id == offer["product_id"]]


def completion(**fields):
    message = ChatCompletionMessage.model_validate({"role": "assistant", **fields})
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def tool_call(name, arguments):
    return completion(tool_calls=[{"type": "function", "id": name, "function": {
        "name": name, "arguments": json.dumps(arguments),
    }}])


class CheckoutTests(TestCase):
    def quote(self, selection="todos", pix=False):
        selected: list[SelectedProduct] = [
            {"product_id": item["product_id"], "name": item["name"], "promotion_id": item["promotion_id"],
             "price": str(item["preco_promocional"])}
            for item in OFFERS
        ]
        return simulate_purchase(
            [], selection, "metropolitana", pix, selected=selected,
            shipping_manual=read_manual(5), promotion_manual=read_manual(6),
        )

    def test_both_promotions_are_retained_across_turns(self):
        thread = {"configurable": {"thread_id": "test-checkout"}}
        self.addCleanup(graph.checkpointer.delete_thread, "test-checkout")
        promotion_schema, _, description = TOOLS["consultar_promocoes"]
        with patch.dict("os.environ", {"CHAT_PROVIDER": "openrouter", "CHAT_MODEL": "test-model"}), \
             patch("pipeline.graph.openrouter.create_client") as factory, \
             patch.dict(TOOLS, {"consultar_promocoes": (promotion_schema, offers, description)}), \
             patch("pipeline.shopping.find_product", side_effect=products), \
             patch("pipeline.shopping.active_promotions", side_effect=offers):
            create = factory.return_value.__enter__.return_value.chat.completions.create
            advertised = "Ohana CK-20 por R$ 439,20 e Kalani KAL-700T por R$ 323,10."
            create.side_effect = [
                tool_call("consultar_promocoes", {}),
                completion(content=advertised),
                completion(content=json.dumps({"trechos": [{"texto": advertised, "fontes": ["fonte_1"]}]})),
                tool_call("simular_compra", {"regiao": "metropolitana"}),
                completion(content="O total é R$ 908,00."),
                completion(content='{"trechos":[{"texto":"O total é R$ 908,00.","fontes":["fonte_1"]}]}'),
            ]
            first = graph.invoke({"message": "Quero dois ukuleles em promoção."}, thread)
            self.assertEqual([item["promotion_id"] for item in first["selected_products"]], ["14", "12"])
            next_turn = graph.invoke({"message": "E se eu levar os dois com frete?"}, thread)
            self.assertIn("R$ 762,30", next_turn["reply"])
            self.assertIn("Frete grátis", next_turn["reply"])
            self.assertNotIn("908,00", next_turn["reply"])

    def test_cheapest_item_gets_freight_without_stacking_pix(self):
        with patch("pipeline.shopping.find_product", side_effect=products), \
             patch("pipeline.shopping.active_promotions", side_effect=offers):
            quote = self.quote("mais_barato", pix=True)
        self.assertEqual(quote["itens"][0]["produto_id"], "127")
        self.assertEqual(quote["total"], "358.10")
        self.assertIn("não acumula", quote["aviso_pix"])

    def test_changed_offers_are_identified(self):
        with patch("pipeline.shopping.find_product", side_effect=products), \
             patch("pipeline.shopping.active_promotions", return_value=[]):
            quote = self.quote()
        self.assertEqual(quote["total"], "908.00")
        self.assertTrue(all(item["oferta_anterior_mudou"] for item in quote["itens"]))

    def test_exact_shipping_threshold_has_no_assumed_rate(self):
        with patch("pipeline.shopping.find_product", return_value=[{**KALANI, "price_brl": 500}]), \
             patch("pipeline.shopping.active_promotions", return_value=[]):
            quote = simulate_purchase(
                ["127"], "todos", "metropolitana", False, selected=[],
                shipping_manual=read_manual(5), promotion_manual=read_manual(6),
            )
        self.assertIsNone(quote["frete"])
        self.assertIsNone(quote["total"])
        self.assertIn("R$ 500,00", quote["aviso_frete"])

    def test_refund_keeps_the_manual_deadline_without_inventing_start(self):
        evidence = [{"id": "manual", "source": "consultar_manual", "data": {"result": read_manual(4)}}]
        answer = refund_and_return_freight("Quem paga o frete de volta e qual é o prazo do reembolso?", evidence)
        self.assertIn("por conta da loja", answer)
        self.assertIn("em até 10 dias úteis", answer)
        self.assertNotIn("após a devolução", answer)
        self.assertIsNone(refund_and_return_freight("Quem paga o frete de volta e qual é o prazo do reembolso?", []))
