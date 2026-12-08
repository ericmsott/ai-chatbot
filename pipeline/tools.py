import json
import re
from pathlib import Path
from subprocess import SubprocessError
from typing import Annotated, Literal
from unicodedata import normalize

from openai import OpenAIError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pipeline.catalog import active_promotions, catalog_options, find_product, list_catalog, search_products
from pipeline.orders import customer_orders, customer_profile
from pipeline.shopping import SelectedProduct, simulate_purchase
from pipeline.store_calendar import black_friday, store_today


MANUAL_PATH = Path(__file__).resolve().parents[1] / "data" / "políticas_da_loja.md"
SECTION = re.compile(r"(?m)^##\s+(\d+)\.\s+")
CAMPAIGN_LINE = re.compile(r"(?m)^-\s+([^:(\n]+)(?:\s*\(([^)\n]+)\))?\s*:\s*(.+)$")


class ToolArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CatalogCategory(ToolArguments):
    categoria: str = Field(
        default="", max_length=80,
        description="Nome exato ou ID: 1 Guitarras, 2 Baixos, 3 Baterias e Percussão, "
        "4 Teclados e Pianos, 5 Violões, 6 Instrumentos de Sopro (Madeiras), "
        "7 Instrumentos de Sopro (Metais), 8 Cordas Orquestrais, 9 Ukuleles.",
    )


class CatalogFilters(CatalogCategory):
    preco_maximo: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    somente_em_estoque: bool = True
    specs: dict[Annotated[str, Field(min_length=1, max_length=50)], str | int | bool] = Field(
        default_factory=dict, max_length=10,
        description="Todos os pares devem corresponder ao JSON de products.specs. "
        "Exemplos: strings='nylon' ou 'steel', electronics='yes' ou 'no', keys=61, "
        "color='Natural', top='Cedro', pieces=5, scale='650mm'. "
        "Use as chaves do catálogo e envie aqui cada especificação obrigatória.",
    )


class ProductSearch(CatalogFilters):
    consulta: str = Field(min_length=1, max_length=1000, description="Preferência semântica do cliente.")


class CatalogListing(CatalogFilters):
    ordem: Literal["menor_preco", "maior_preco", "nome"] = "nome"
    pagina: int = Field(default=1, ge=1, le=1000)
    por_pagina: int = Field(default=5, ge=1, le=10)


class CatalogOptions(CatalogCategory):
    especificacao: str = Field(
        default="", max_length=50, description="Chave de specs opcional, como keys ou electronics.",
    )


class ProductLookup(ToolArguments):
    nome_ou_id: str = Field(min_length=1, max_length=160)


class PromotionLookup(CatalogCategory):
    produto_id: str = Field(default="", max_length=80)
    somente_em_estoque: bool = False


class OrderDetails(ToolArguments):
    pedido_id: str = Field(min_length=1, max_length=80, description="Número exato do pedido.")


class ManualLookup(ToolArguments):
    secao: int = Field(
        ge=1, le=10,
        description="1 Loja e endereço, 2 horários, 3 pagamentos, 4 trocas, devoluções e reembolso, "
        "5 frete e entrega, 6 promoções, 7 atendimento, 8 garantia, 9 privacidade, 10 disposições finais.",
    )


class PurchaseQuote(ToolArguments):
    produto_ids: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        default_factory=list, max_length=5,
        description="IDs exatos do catálogo. Deixe vazio para os produtos já apresentados na conversa.",
    )
    selecao: Literal["todos", "mais_barato"] = "todos"
    regiao: Literal["", "metropolitana", "outra"] = Field(
        default="", description="Informe metropolitana para entrega na região metropolitana de Campo Grande.",
    )
    pix: bool = Field(default=False, description="Marque se o cliente pediu desconto no Pix.")


class CampaignLookup(ToolArguments):
    campanha: str = Field(
        min_length=1, max_length=100,
        description="Nome da campanha, como Black Friday, Aniversário da Loja ou Semana do Músico.",
    )
    ano: int | None = Field(
        default=None, ge=1900, le=9998,
        description="Ano solicitado. Se houver uma data de calendário calculável, o padrão é o ano atual.",
    )


def read_manual(secao: int) -> str:
    content = MANUAL_PATH.read_text(encoding="utf-8")
    sections = list(SECTION.finditer(content))
    for index, heading in enumerate(sections):
        if int(heading[1]) == secao:
            end = sections[index + 1].start() if index + 1 < len(sections) else len(content)
            return content[heading.start():end].strip()
    return ""


def campaign_key(name: str) -> str:
    normalized = normalize("NFKD", name.casefold()).encode("ascii", "ignore").decode("ascii")
    return " ".join(normalized.replace("-", " ").replace("_", " ").split())


def campaign_details(campanha: str, ano: int | None) -> dict:
    key = campaign_key(campanha)
    try:
        manual = read_manual(6)
    except FileNotFoundError:
        manual = ""
    campaigns = {
        campaign_key(title): {"nome": title.strip(), "periodo_no_manual": period or None, "politica": policy}
        for title, period, policy in CAMPAIGN_LINE.findall(manual)
    }
    calendar_rules = {"black friday": black_friday}
    rule = calendar_rules.get(key)
    calendar = None
    if rule:
        today = store_today()
        edition = rule(today.year if ano is None else ano)
        next_year = today.year + int(rule(today.year) < today)
        calendar = {
            "hoje": today.isoformat(),
            "data_da_edicao": edition.isoformat(),
            "data_da_proxima_edicao": rule(next_year).isoformat(),
        }

    return {
        "campanha_no_manual": campaigns.get(key),
        "calendario": calendar,
        "campanhas_no_manual": [item["nome"] for item in campaigns.values()],
        "escopo": "A data de calendário não confirma a vigência da oferta. "
        "Preços por produto exigem confirmação no catálogo.",
    }


TOOLS = {
    "buscar_produtos": (ProductSearch, search_products, "Recomenda produtos reais por similaridade e filtros obrigatórios."),
    "listar_catalogo": (CatalogListing, list_catalog, "Conta e lista produtos por filtros exatos, com ordem de preço ou nome e paginação."),
    "consultar_categorias_specs": (CatalogOptions, catalog_options, "Lista categorias, estoque agregado e valores reais das especificações cadastradas."),
    "consultar_produto": (ProductLookup, find_product, "Consulta preço, estoque e specs de um produto pelo nome, modelo ou ID."),
    "consultar_promocoes": (PromotionLookup, active_promotions, "Cruza promoções ativas com produtos e retorna preço original, desconto e preço promocional."),
    "simular_compra": (PurchaseQuote, simulate_purchase, "Revalida produtos e ofertas da seleção da conversa e calcula o total, o frete e o Pix. Use para orçamento, compra conjunta e opção mais barata."),
    "consultar_manual": (ManualLookup, read_manual, "Consulta uma seção do manual da loja para informações e políticas."),
    "consultar_campanha": (CampaignLookup, campaign_details, "Consulta datas de calendário, quando calculáveis, e regras do manual para campanhas sazonais como Black Friday, Aniversário da Loja e Semana do Músico."),
    "consultar_meus_pedidos": (ToolArguments, customer_orders, "Lista os pedidos do cliente desta sessão, itens, status, data prevista e dias corridos restantes."),
    "consultar_detalhes_pedido": (OrderDetails, customer_orders, "Consulta total, pagamento, rastreio e itens de um pedido específico desta sessão."),
    "consultar_meu_cadastro": (ToolArguments, customer_profile, "Consulta nome, cidade, e-mail e telefone mascarados do cliente da sessão."),
}
SESSION_TOOLS = {"consultar_meus_pedidos", "consultar_detalhes_pedido", "consultar_meu_cadastro"}

TOOL_SCHEMAS = [
    {"type": "function", "function": {
        "name": name, "description": description, "parameters": arguments.model_json_schema(),
    }}
    for name, (arguments, _, description) in TOOLS.items()
]


def run_tool(
    name: str, arguments: str, *, customer_id: str = "", selected: list[SelectedProduct] | None = None,
) -> str:
    if name not in TOOLS:
        return json.dumps({"error": "Ferramenta desconhecida."})
    schema, execute, _ = TOOLS[name]
    try:
        values = schema.model_validate_json(arguments)
    except ValidationError:
        return json.dumps({"error": "Argumentos inválidos. Confira o esquema da ferramenta."})
    try:
        if name in SESSION_TOOLS:
            if not customer_id:
                return json.dumps({"error": "Entre para consultar seus dados."})
            result = execute(customer_id=customer_id, **values.model_dump())
        elif name == "simular_compra":
            result = execute(
                **values.model_dump(), selected=selected or [],
                shipping_manual=read_manual(5), promotion_manual=read_manual(6),
            )
        else:
            result = execute(**values.model_dump())
        return json.dumps({"result": result}, ensure_ascii=False)
    except (OpenAIError, OSError, SubprocessError, RuntimeError, ValueError):
        return json.dumps({"error": "A fonte de dados está temporariamente indisponível."})
