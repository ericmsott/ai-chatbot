# AI Chatbot · Empório da Música

[English](README.md)

Assistente de atendimento em português brasileiro. A interface web permite entrar com um e-mail do cadastro de teste e conversar sobre instrumentos, estoque, preços, promoções, políticas da loja e os pedidos vinculados à sessão.

## Como rodar

### Pré-requisitos

- Docker Engine e Docker Compose.
- Uma chave do OpenRouter com acesso ao modelo de chat e ao modelo de embeddings.
- Acesso à internet para baixar as imagens, os pacotes Python e os modelos do Docling, e para chamar a API do OpenRouter.
- O PDF e os seis CSVs originais em `data/`. A pasta é ignorada pelo Git e precisa ser preenchida localmente.

  > Use `data/políticas_da_loja.pdf` com acento no nome. Os CSVs devem seguir o padrão `<prefixo> - <tabela>.csv`, com os nomes de tabela `categories`, `customers`, `order_items`, `orders`, `products` e `promotions`.

### Variáveis de ambiente

Crie um arquivo `.env` na raiz com esta configuração e substitua os valores de exemplo:

```dotenv
FLASK_RUN_PORT=5000
FLASK_SECRET_KEY=troque-por-um-segredo-longo-e-aleatorio

POSTGRES_DB=ai_chatbot
POSTGRES_USER=ai_chatbot
POSTGRES_PASSWORD=troque-por-uma-senha-forte

CHAT_PROVIDER=openrouter
CHAT_MODEL=qwen/qwen4-35b-a3b
OPENROUTER_API_KEY=cole-sua-chave-aqui
PRODUCT_EMBEDDING_MODEL=baai/bge-m3
```

- `FLASK_SECRET_KEY` assina a sessão do navegador. Sem ela, o Flask gera uma chave a cada inicialização.
- `CHAT_PROVIDER=openai` também é aceito. Nesse caso, informe um modelo OpenAI compatível com chamadas de ferramentas e saída JSON em `CHAT_MODEL`, além de `OPENAI_API_KEY`. A geração dos embeddings do catálogo continua usando o OpenRouter.
- `PRODUCT_EMBEDDING_MODEL` é opcional. O padrão é `baai/bge-m3`. A coluna atual exige um modelo de embedding com vetores de 1.024 dimensões.
- `CHAT_PROVIDER=simulated` serve para testar a interface local. Ele apenas repete a mensagem e dispensa a chave de chat. O Compose ainda executa a etapa de embeddings e precisa da chave do OpenRouter se houver vetores pendentes.
- Se o volume do PostgreSQL já existir, mantenha as credenciais usadas na primeira inicialização ou altere a senha no próprio banco.

Alternativamente você pode utilizar um modelo de texto pela OpenAI

```
CHAT_PROVIDER=openai
CHAT_MODEL=gpt-5-mini
OPENAI_API_KEY=cole-sua-chave-da-openai-aqui
```


### Subir o projeto

Na raiz do repositório:

```bash
docker compose up -d --build
docker compose logs -f app
```

Use `sudo docker compose` se sua instalação exige acesso administrativo ao Docker. Quando o Flask estiver rodando, abra [http://localhost:5000](http://localhost:5000), ou a porta definida em `FLASK_RUN_PORT`, e selecione um e-mail de teste. No Docker, o cadastro vem da tabela `customers` do PostgreSQL. Na demo local sem banco, a lista vem do CSV.

Na inicialização, o Compose sobe o PostgreSQL com pgvector e importa os CSVs em tabelas ainda inexistentes. Em seguida, o contêiner do app carrega ou gera os embeddings, converte o PDF em `data/políticas_da_loja.md` e só então inicia o Flask. O primeiro build e a primeira conversão podem demorar. O contêiner usa PyTorch para CPU, e o cache dos modelos do Docling fica em um volume. Os vetores também ficam em `data/embeddings_cache`, para serem reaproveitados se o banco for recriado.

Para incorporar mudanças no código, rode `docker compose up -d --build app`. Para encerrar os serviços preservando os volumes, use `docker compose down`.

### Testar a interface sem Docker

Com `uv` instalado e os CSVs em `data/`, defina `CHAT_PROVIDER=simulated` no `.env` e execute:

```bash
uv run --env-file .env flask --app app run
```

Esse modo testa o login demonstrativo, o formulário e a sessão. As consultas ao PostgreSQL e as respostas do modelo são exercitadas no fluxo completo via Docker.

### Gerar conversas de exemplo

A pasta [examples](examples/) contém transcrições de conversas com perfis diferentes. Com o serviço `app` em execução, o [gerador](examples/gerar.py) cria novas transcrições usando o Flask, o LangGraph e o modelo configurado:

```bash
python3 examples/gerar.py
python3 examples/gerar.py --only 05-compra-para-oficina.md
```

Acrescente `--sudo` se necessário. Cada cenário usa um cliente distinto, com duas ou três interações, e registra no Markdown o modelo que produziu a saída.

### Testes locais

Com o Markdown do manual em `data/`, rode `uv run --locked python -m unittest discover -s tests`. Os testes exercitam a seleção de ofertas em mais de um turno, o cálculo da compra e a preservação da política de reembolso, usando serviços simulados.

## Decisões técnicas

| Decisão | Justificativa |
| --- | --- |
| Flask e HTML com JavaScript | A mesma aplicação entrega a página, mantém a sessão e expõe `POST /api/chat`. O navegador consegue chamar o endpoint da mesma origem com `fetch`, e as chaves ficam no servidor. |
| LangGraph e loop ReAct | O modelo escolhe ferramentas em um loop limitado e recebe os resultados antes de redigir a resposta. O grafo mantém por sessão o nome e as últimas 12 mensagens, com `InMemorySaver`. |
| Qwen via OpenRouter | O modelo configurado suporta chamadas de ferramentas e respostas JSON. A API compatível com o SDK da OpenAI permite reaproveitar o cliente para chat e embeddings e manter configurável a escolha do modelo. |
| PostgreSQL e pgvector | A busca semântica compara o embedding da pergunta com `products.description_embedding`. A consulta também aplica condições exatas de categoria, preço, estoque e `specs`. Listagens, contagens, preços e pedidos usam consultas SQL específicas, com os valores passados como parâmetros. |
| `baai/bge-m3` para embeddings | O modelo atende consultas em português e produz vetores de 1.024 dimensões. A busca usa o mesmo modelo da indexação. A migração reaproveita vetores associados ao mesmo modelo e ao mesmo texto. |
| Docling Slim e consulta ao manual por seção | O Docling preserva cabeçalhos do PDF em Markdown. Como o manual é curto e tem seções numeradas, o agente recupera a seção pertinente sem criar um índice vetorial para políticas. A ferramenta de campanhas distingue data de calendário de período registrado no manual. |
| Persona e verificação de evidências | O prompt inclui o tom da loja, a data de Campo Grande e regras de concisão. O nó final compara o rascunho com os resultados das ferramentas do turno, retira afirmações sem apoio e confere somas e subtrações monetárias a partir de valores nas evidências. Só a resposta revisada entra no histórico. |
| Simulação de compra | O grafo guarda os IDs dos produtos e as ofertas apresentados. A ferramenta de simulação revalida preço, promoção e estoque, calcula frete e Pix pelo manual e gera os valores exibidos ao cliente. |

As consultas de pedidos e cadastro recebem o ID da sessão do lado do servidor. O modelo escolhe a ferramenta e, quando necessário, o número do pedido. Os contatos retornam mascarados.

O Qwen via OpenRouter foi usado nos testes do protótipo. Para produção, eu avaliaria OpenAI e Google Gemini com métricas de qualidade, latência e custo do atendimento.

### Fluxo de uma mensagem

A interface envia a mensagem ao Flask. O servidor recupera a identidade do cliente da sessão e chama o LangGraph com o identificador da conversa. O grafo recupera o histórico e a seleção de produtos. O modelo recebe esse contexto, a persona da loja e a data local.

```mermaid
flowchart TD
    user["Cliente envia a mensagem"] --> api["Navegador chama POST /api/chat"]
    api --> session["Flask valida a sessão e a mensagem"]
    session --> state["LangGraph recupera o estado da conversa"]
    state --> model["Modelo recebe a persona, o contexto e as ferramentas"]
    model --> tool{"Solicitou uma ferramenta?"}
    tool -->|Sim| execute["Servidor valida os argumentos e executa a consulta"]
    execute --> evidence["Resultado volta ao modelo e é guardado como evidência do turno"]
    evidence --> model
    tool -->|Não| draft["Rascunho da resposta"]
    draft --> review["Nó final revisa com as evidências do turno"]
    review --> save["LangGraph salva a resposta e a seleção no estado"]
    save --> reply["Flask devolve a resposta e a página exibe o texto"]
```

O ciclo de ferramentas tem até quatro rodadas. Saudações simples têm uma resposta local, e a simulação de compra insere o orçamento calculado pelo código no nó final. [Rota Flask](app.py) · [Grafo](pipeline/graph.py)

### Recuperação no catálogo e no manual

**Busca semântica no catálogo.** Em “Quais violões de náilon em estoque até R$ 1.000 você recomenda?”, o modelo pode chamar `buscar_produtos`. Os filtros determinam quais produtos podem aparecer. O vetor ordena os candidatos pela proximidade com a descrição do que o cliente procura.

```mermaid
flowchart TD
    question["Pedido de recomendação com preferências e filtros"] --> tool["buscar_produtos recebe consulta, categoria, preço, estoque e specs"]
    tool --> embedding["OpenRouter gera o vetor da consulta com BGE-M3"]
    embedding --> filters["PostgreSQL aplica os filtros ao catálogo"]
    filters --> ranking["pgvector ordena os produtos elegíveis pela distância cosseno"]
    ranking --> result["Fichas dos produtos voltam ao modelo como evidência"]
```

Consultas por nome de um modelo, contagem e ordenação exata por preço usam ferramentas SQL sem gerar um vetor para a pergunta. [Catálogo](pipeline/catalog.py)

**Consulta às políticas.** Em “Posso devolver uma compra online?”, o modelo escolhe a seção de trocas e devoluções. O Docling já converteu o PDF na inicialização. Em cada consulta, a ferramenta lê a seção do Markdown pelos cabeçalhos e entrega o texto ao modelo.

```mermaid
flowchart TD
    question["Dúvida sobre devolução, horário ou outra política"] --> model["Modelo identifica o assunto"]
    model --> tool["consultar_manual recebe o número da seção"]
    document["Markdown gerado pelo Docling na inicialização"] --> tool
    tool --> section["Ferramenta lê a seção pelos cabeçalhos"]
    section --> evidence["Trecho do manual volta ao modelo como evidência"]
```

Essa recuperação dispensa busca vetorial. Se a pergunta combinar fontes, como o preço de um produto e a regra de entrega, o agente pode consultar o catálogo e o manual no mesmo turno. [Consulta às políticas](pipeline/tools.py)

### Simulação de compra

Quando o cliente pergunta “E se eu levar os dois com frete?”, `simular_compra` pode usar os IDs e as ofertas da seleção guardada no estado. A ferramenta confere os valores no banco e consulta as regras de frete e Pix do manual.

```mermaid
flowchart TD
    question["Cliente pede o total da seleção"] --> quote["simular_compra"]
    state["Produtos e ofertas guardados na conversa"] --> quote
    quote --> current["Revalida preços, promoções e estoque no PostgreSQL"]
    current --> rules["Aplica regras de frete e Pix do manual"]
    rules --> total["Calcula o orçamento em Python"]
    total --> final["Nó final insere o orçamento na resposta"]
```

Se uma oferta mudou, o orçamento indica a mudança. Quando a política deixa o valor do frete indefinido, como no caso de exatamente R$ 500, a ferramenta informa a lacuna. [Simulação de compra](pipeline/shopping.py)

## Limitações e próximos passos

- **Identidade e privacidade.** O dropdown de e-mails serve para demonstração com dados fictícios. Em produção, eu reutilizaria a autenticação existente da loja. Como alternativa, integraria o login com Google via OpenID Connect, permitindo contas de domínios diferentes. Vincularia o identificador estável do Google (`sub`) ao cadastro da loja só após confirmar o vínculo pelo login da loja ou por um canal já verificado no cadastro. O backend verificaria a titularidade do pedido em cada consulta e limitaria os dados pessoais enviados ao modelo. [Google OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect)
- **Atualização da base.** Os CSVs são uma fotografia da operação e a importação atual preserva tabelas existentes. Em produção, usaria o ERP ou a base proprietária da loja como fonte de verdade de preços, estoque, promoções e pedidos. Consultas que precisam de dados atualizados usariam a API da loja. Uma carga incremental atualizaria o catálogo de busca por ID estável e recalcularia o embedding só quando a descrição mudasse.
- **Dados e encaminhamento.** Promoções precisam de início e fim de vigência, e a elegibilidade para devolução depende da data efetiva de recebimento. Para cotar frete por CEP, acompanhar movimentações da transportadora ou registrar reclamações, eu integraria os serviços responsáveis. Quando o agente não conseguir confirmar um dado, ou o caso exigir uma exceção, ele deve encaminhar ao atendimento humano com um resumo do que já foi apurado.
- **Avaliação do agente.** Eu versionaria um *golden set* em português com perguntas, respostas esperadas ou critérios de aprovação, fontes de referência e contexto dos turnos anteriores. Incluiria consultas simples, combinações de catálogo com manual, casos sem dados, tentativas de desviar o agente e acesso a pedidos de outra conta. Usaria verificações determinísticas para preços, totais, datas, ferramenta escolhida e escopo de acesso. Antes de trocar prompt, modelo ou ferramenta, compararia os resultados em uma amostra reservada para regressão, incluindo acertos, omissões e afirmações sem suporte. [Boas práticas de avaliação](https://developers.openai.com/api/docs/guides/evaluation-best-practices)
- **Avaliação da recuperação e do grounding.** Avaliaria separadamente se a busca encontrou os produtos e as seções corretas e se a resposta preservou os fatos sustentados por essas fontes. Mediria Recall@k no catálogo e acerto de seção no manual. Usaria Ragas para precisão e recall do contexto onde houver referências anotadas, e fidelidade da resposta. Para casos abertos, usaria um LLM como juiz com uma rubrica explícita, comparando suas notas com uma amostra revisada por pessoas. Também compararia o mesmo rascunho antes e depois do grounding, para detectar tanto correções quanto fatos corretos removidos. [Métricas do Ragas](https://docs.ragas.io/en/latest/concepts/metrics/available_metrics/)
- **Operação.** Eu usaria um servidor WSGI com checkpoints compartilhados entre processos e separaria as credenciais de ingestão das credenciais de leitura do chatbot.
- **Logs e monitoramento.** Hoje o app registra avisos pontuais de falha. Eu adicionaria logs estruturados em JSON com um ID por requisição para ligar os eventos do Flask, do LangGraph e dos provedores. Registraria a etapa, a ferramenta chamada, a duração, o resultado, os tokens e o custo quando disponível. Centralizaria os logs no Loki e usaria o Grafana para investigar falhas e acompanhar painéis e alertas de erros e latência. Chaves, e-mails e conteúdo de conversas ficariam fora dos logs por padrão. [Grafana Loki](https://grafana.com/docs/loki/latest/)

## Uso de assistente de código

Usei o **Codex, baseado em GPT-6.2-Sol**, durante o desenvolvimento. O fluxo foi iterativo: discuti as opções com o assistente e escolhi a direção do projeto antes de implementar cada etapa, do esqueleto Flask à memória, ao Docker e às ferramentas de consulta. O Codex inspecionou os CSVs e o manual, escreveu o código e simulou dependências nos testes quando o ambiente de execução não conseguia acessar o Docker ou o OpenRouter.

Também rodei o app e o gerador de exemplos no meu ambiente. Revisamos as transcrições para conferir cálculos, comparar respostas com as fontes e identificar detalhes inventados ou desnecessários. Essa revisão motivou a rodada de verificação. As conversas de exemplo foram respondidas pelo modelo configurado no app via OpenRouter; o Codex ajudou a escrever os cenários e a avaliar as respostas.
