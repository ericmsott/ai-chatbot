# AI Chatbot · Empório da Música

[Português (Brasil)](README_pt.md)

A Brazilian Portuguese customer service assistant for Empório da Música, a musical instrument store in Campo Grande, Brazil. Customers can select a demo account and ask about instruments, stock, prices, promotions, store policies, and orders linked to their session.

## Getting started

### Prerequisites

- Docker Engine and Docker Compose.
- An OpenRouter API key with access to the chat and embedding models.
- Internet access to download Docker images, Python packages, and Docling models, and to call OpenRouter.
- The original PDF and six CSV files in `data/`. Git ignores this directory, so add those files locally.

> Keep the accent in `data/políticas_da_loja.pdf`. CSV filenames must follow the pattern `<prefix> - <table>.csv`, where the table names are `categories`, `customers`, `order_items`, `orders`, `products`, and `promotions`.

### Environment variables

Create a `.env` file at the repository root and replace the placeholder values.

```dotenv
FLASK_RUN_PORT=5000
FLASK_SECRET_KEY=replace-with-a-long-random-secret

POSTGRES_DB=ai_chatbot
POSTGRES_USER=ai_chatbot
POSTGRES_PASSWORD=replace-with-a-strong-password

CHAT_PROVIDER=openrouter
CHAT_MODEL=qwen/qwen4-35b-a3b
OPENROUTER_API_KEY=your-openrouter-api-key
PRODUCT_EMBEDDING_MODEL=baai/bge-m3
```

- `FLASK_SECRET_KEY` signs the browser session. Without it, Flask generates a new key at startup.
- `PRODUCT_EMBEDDING_MODEL` defaults to `baai/bge-m3`. The database column requires a model that returns 1,024-dimensional vectors.
- `CHAT_PROVIDER=simulated` echoes messages and lets you test the interface without a chat API key. Docker Compose still runs the embedding job, which needs the OpenRouter key if any vectors are missing.
- If the PostgreSQL volume already exists, keep the credentials from its first initialization or change the password in the database.

The chat can also call OpenAI directly. Choose a model that supports tool calling and JSON output. Keep the OpenRouter key for product and query embeddings.

```dotenv
CHAT_PROVIDER=openai
CHAT_MODEL=gpt-5-mini
OPENAI_API_KEY=your-openai-api-key
```

### Start the app

From the repository root, start the services and follow the application logs.

```bash
docker compose up -d --build
docker compose logs -f app
```

Use `sudo docker compose` if your installation requires elevated access. Once Flask is running, open [http://localhost:5000](http://localhost:5000) or the port set in `FLASK_RUN_PORT`, and select a demo email. In Docker, the login reads the PostgreSQL `customers` table. The local demo uses the CSV when no database is configured.

On startup, Compose brings up PostgreSQL with pgvector and imports the CSVs into tables that do not yet exist. The app container then loads or generates embeddings, converts the PDF to `data/políticas_da_loja.md`, and starts Flask. The first build and conversion can take some time. The container uses CPU-only PyTorch and keeps the Docling model cache in a Docker volume. Embeddings are also saved to `data/embeddings_cache` for reuse if the database is recreated.

Run `docker compose up -d --build app` to pick up code changes. Run `docker compose down` to stop the services while preserving their volumes.

### Test the interface without Docker

Install `uv`, place the CSVs in `data/`, set `CHAT_PROVIDER=simulated` in `.env`, and run the app locally.

```bash
uv run --env-file .env flask --app app run
```

This mode exercises the demo login, message form, and session. The full Docker flow exercises PostgreSQL queries and model responses.

### Generate sample conversations

The [examples](examples/) directory contains transcripts for several customer profiles. With the `app` service running, use the [generator](examples/gerar.py) to create transcripts through Flask, LangGraph, and the configured OpenRouter model.

```bash
python3 examples/gerar.py
python3 examples/gerar.py --only 05-compra-para-oficina.md
```

Add `--sudo` if Docker requires it. Each scenario uses a different customer and has two or three turns. The English header records the profile and the model. The conversation itself stays in Brazilian Portuguese.

### Local tests

With the manual's Markdown file in `data/`, run the regression suite.

```bash
uv run --locked python -m unittest discover -s tests
```

The tests exercise offer selection across turns, purchase calculations, and refund policy wording with simulated services.

## Technical decisions

| Decision | Rationale |
| --- | --- |
| Flask and HTML with JavaScript | The same app serves the page, manages the session, and exposes `POST /api/chat`. The browser calls the same-origin endpoint with `fetch`, and API keys stay on the server. |
| LangGraph and a ReAct loop | The model selects tools in a bounded loop and receives their results before drafting a reply. LangGraph tracks the customer name and the 12 most recent messages in each session with `InMemorySaver`. |
| Qwen via OpenRouter | The configured model supports tool calls and JSON output. The OpenAI-compatible API lets the app reuse the SDK for chat and embeddings and makes the chat model configurable. |
| PostgreSQL and pgvector | Semantic search compares the query embedding with `products.description_embedding`. SQL applies exact category, price, stock, and `specs` filters. Listings, counts, prices, and orders use purpose-built SQL queries with parameters. |
| `baai/bge-m3` for embeddings | The model supports Portuguese queries and produces 1,024-dimensional vectors. Search and indexing use the same model. The migration reuses vectors when the model and description match. |
| Docling Slim and section-level manual retrieval | Docling preserves the PDF headings in Markdown. The short, numbered manual can be retrieved by section without a vector index. The campaign tool distinguishes calendar dates from the periods recorded in the manual. |
| Persona and evidence verification | The prompt sets the store's tone, the current date in Campo Grande, and guidelines for concise replies. The final node reviews draft claims against tool results from the current turn and checks monetary additions and subtractions against source values. Only the final reply enters the history. |
| Purchase quotes | The graph records the product IDs and offers presented to the customer. The quote tool rechecks prices, promotions, and stock, applies the manual's shipping and Pix rules, and calculates the amounts shown to the customer. |

The server passes the customer ID from the session to tools that look up orders or account details. The model selects the tool and can supply an order number when needed. The account tool masks contact details.

I used Qwen via OpenRouter to test the prototype. For production, I would evaluate OpenAI and Google Gemini on answer quality, latency, and cost per interaction.

### Message flow

The browser sends the message to Flask. The server takes the customer identity from the session and invokes LangGraph with the conversation ID. The graph restores the message history and product selection. The model receives that context, the store persona, and the local date.

```mermaid
flowchart TD
    user["Customer sends a message"] --> api["Browser calls POST /api/chat"]
    api --> session["Flask validates the session and message"]
    session --> state["LangGraph restores conversation state"]
    state --> model["Model receives the persona, context, and tools"]
    model --> tool{"Did the model request a tool?"}
    tool -->|Yes| execute["Server validates arguments and executes the query"]
    execute --> evidence["Result returns to the model and becomes evidence for this turn"]
    evidence --> model
    tool -->|No| draft["Draft reply"]
    draft --> review["Final node reviews the draft against the evidence"]
    review --> save["LangGraph saves the reply and product selection"]
    save --> reply["Flask returns the reply and the browser displays it"]
```

The tool loop runs for up to four rounds. Simple greetings use a local reply, and the final node inserts purchase quotes calculated in code. [Flask route](app.py) · [Graph](pipeline/graph.py)

### Catalog and manual retrieval

**Semantic catalog search.** For “Quais violões de náilon em estoque até R$ 1.000 você recomenda?”, the model can call `buscar_produtos`. Exact filters determine which products qualify. Vector similarity ranks those products by how closely their descriptions match the request.

```mermaid
flowchart TD
    question["Recommendation request with preferences and filters"] --> tool["buscar_produtos receives the query and filters"]
    tool --> embedding["OpenRouter embeds the query with BGE-M3"]
    embedding --> filters["PostgreSQL applies catalog filters"]
    filters --> ranking["pgvector ranks eligible products by cosine distance"]
    ranking --> result["Matching product records return to the model as evidence"]
```

Model-name lookups, counts, and exact price ordering use SQL tools without embedding the question. [Catalog](pipeline/catalog.py)

**Policy lookup.** For “Posso devolver uma compra online?”, the model selects the returns section. Docling converts the PDF at startup. At query time the tool reads the relevant Markdown section using its headings and returns the text to the model.

```mermaid
flowchart TD
    question["Question about returns, opening hours, or another policy"] --> model["Model identifies the topic"]
    model --> tool["consultar_manual receives the section number"]
    document["Docling generates Markdown at startup"] --> tool
    tool --> section["Tool reads the section by heading"]
    section --> evidence["Manual excerpt returns to the model as evidence"]
```

This lookup uses section headings and does not require vector search. When a question combines sources, such as the product price and rules for local delivery, the agent can consult both the catalog and the manual in the same turn. [Policy tools](pipeline/tools.py)

### Purchase quote

When a customer asks “E se eu levar os dois com frete?”, `simular_compra` can use the product and offer IDs already stored in the conversation. It rechecks the database and applies the shipping and Pix rules from the manual.

```mermaid
flowchart TD
    question["Customer asks for the total for their selection"] --> quote["simular_compra"]
    state["Products and offers stored in the conversation"] --> quote
    quote --> current["Recheck prices, promotions, and stock in PostgreSQL"]
    current --> rules["Apply shipping and Pix rules from the manual"]
    rules --> total["Calculate the quote in Python"]
    total --> final["Final node inserts the quote into the reply"]
```

If an offer changes, the quote indicates the change. If the manual leaves the shipping charge undefined, as it does for a subtotal of exactly R$500, the tool reports that gap. [Purchase quote](pipeline/shopping.py)

## Limitations and next steps

- **Identity and privacy.** The email dropdown is for a demo with fictional data. In production, I would reuse the store's authentication system or offer Google sign-in through OpenID Connect, allowing accounts from different domains. I would link Google's stable subject identifier (`sub`) to the store account only after confirming the link through the store's login or an already verified channel. The backend would check order ownership on each request and limit the personal data sent to the model. [Google OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect)
- **Data freshness.** The CSVs are a snapshot, and the importer preserves existing tables. In production, the ERP or the store's own database would be the source of truth for pricing, stock, promotions, and orders. Queries that depend on fresh data would use the store API. An incremental job would update the search catalog by stable product ID and regenerate embeddings only when descriptions change.
- **Missing data and human handoff.** Promotions need start and end dates, and return eligibility depends on the actual receipt date. Shipping quotes by postal code, live carrier tracking, and complaint registration need separate integrations. If the agent cannot verify a fact or the case needs an exception, it should hand the conversation to a person with a summary of what it confirmed.
- **Agent evaluation.** I would version a Portuguese golden set with questions, expected answers or pass criteria, reference sources, and previous turns. It would cover simple queries, catalog-and-policy combinations, missing data, attempts to redirect the agent, and cross-account order requests. Deterministic checks would cover prices, totals, dates, tool selection, and access scope. A held-out regression set would measure correct facts, omissions, and unsupported claims before changing prompts, models, or tools. [Evaluation best practices](https://developers.openai.com/api/docs/guides/evaluation-best-practices)
- **Retrieval and grounding evaluation.** I would measure whether retrieval found the right products or sections and whether the reply preserved the facts supported by those sources. I would track catalog Recall@k and manual section accuracy. Ragas could measure context precision and recall where annotated references exist, as well as response faithfulness. For open-ended cases, I would use an LLM judge with a clear rubric and check its ratings against a human-reviewed sample. Comparing the same draft before and after grounding would reveal both corrections and correct facts that the review removed. [Ragas metrics](https://docs.ragas.io/en/latest/concepts/metrics/available_metrics/)
- **Production operations.** I would use a WSGI server with conversation checkpoints shared across workers and separate ingestion credentials from the chatbot's read-only database credentials.
- **Logging and monitoring.** The app currently logs individual failures. I would add structured JSON logs and a request ID to correlate events across Flask, LangGraph, and model providers. Logs would include the stage, tool, duration, outcome, tokens, and cost when available. I would centralize logs in Loki and use Grafana to investigate failures and set up error and latency dashboards and alerts. API keys, email addresses, and conversation content would stay out of logs by default. [Grafana Loki](https://grafana.com/docs/loki/latest/)

## Use of an AI coding assistant

I used **Codex, based on GPT-6.2-Sol**, throughout development. I discussed trade-offs with the assistant and chose the direction before implementing each stage, from the Flask scaffold to conversation memory, Docker, and the query tools. Codex inspected the CSVs and the manual, wrote code, and simulated dependencies in tests when its environment could not access Docker or OpenRouter.

I also ran the app and the example generator in my own environment. We reviewed the transcripts to check calculations, compare answers with their sources, and identify unsupported or unnecessary details. That review led to the evidence verification step. The chat model configured in the app generated the example replies via OpenRouter. Codex helped write the scenarios and review the outputs.
