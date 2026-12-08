"""Gera transcrições pelo Flask, LangGraph e OpenRouter do app em Docker."""

import argparse
import json
import os
import subprocess
from pathlib import Path


SCENARIOS = {
    "01-musico-iniciante.md": (
        "Primeiro violão",
        "Pessoa que está começando a tocar e tem orçamento limitado.",
        [
            "Quero um violão de náilon para começar, em estoque, até R$ 1.000. Quais são as duas opções mais baratas?",
            "Qual é a diferença de material do tampo entre essas duas opções?",
        ],
    ),
    "02-musico-buscando-promocao.md": (
        "Garimpando promoções",
        "Músico que compara preços e quer entender as regras de desconto.",
        [
            "Tem violão em promoção e disponível agora? Mostre o preço original e o promocional.",
            "Posso acumular a promoção com desconto no Pix?",
            "E na Black Friday, o que dá para confirmar sobre os preços?",
        ],
    ),
    "03-cliente-pos-compra.md": (
        "Devolução de compra online",
        "Cliente que se arrependeu de uma compra feita pela internet.",
        [
            "Comprei um teclado online, recebi há quatro dias e me arrependi. Posso pedir devolução?",
            "Quem paga o frete de volta e qual é o prazo do reembolso?",
        ],
    ),
    "04-cliente-da-regiao.md": (
        "Visita à loja e entrega local",
        "Cliente da região de Campo Grande que avalia comprar na loja física ou pedir entrega.",
        [
            "Qual é o endereço da loja e até que horas ela abre no sábado?",
            "Se eu comprar um instrumento de R$ 650 na região metropolitana, quanto fica o frete e qual é o prazo?",
        ],
    ),
    "05-compra-para-oficina.md": (
        "Compra para uma oficina de música",
        "Professor da região metropolitana de Campo Grande que precisa de dois instrumentos para a turma.",
        [
            "Quero um ukulele concert e um tenor, ambos com cordas de náilon, sem captação, "
            "em estoque e em promoção. Com R$ 800 no total para os dois, quais modelos cabem? "
            "Mostre o preço original e o promocional de cada um.",
            "Qual deles tem tampo sólido? Se eu levar os dois, quanto pago com entrega "
            "na região metropolitana de Campo Grande e em quantos dias úteis chegam?",
            "Se eu levar só o mais barato em promoção, quanto fica com o frete? "
            "Posso aplicar o desconto do Pix nesse cálculo?",
        ],
    ),
}


def generate_transcripts(only: str | None = None) -> dict[str, str]:
    from app import app, load_customers

    provider = os.getenv("CHAT_PROVIDER", "").strip().lower()
    model = os.getenv("CHAT_MODEL", "").strip()
    if provider != "openrouter" or not model:
        raise RuntimeError("Configure CHAT_PROVIDER=openrouter e CHAT_MODEL no serviço app.")

    customers = load_customers()
    if len(customers) < len(SCENARIOS):
        raise RuntimeError(f"São necessários {len(SCENARIOS)} clientes cadastrados para executar as conversas.")

    transcripts = {}
    for (email, customer), (filename, (title, profile, questions)) in zip(
        customers.items(), SCENARIOS.items(),
    ):
        if only and filename != only:
            continue
        name = customer["name"].split()[0]
        parts = [
            f"# {name} · {title}",
            f"Gerado pelo pipeline Flask/LangGraph com {model} via OpenRouter.",
            f"Perfil simulado: {profile}",
            "---",
        ]
        with app.test_client() as browser:
            if browser.post("/login", data={"email": email}).status_code != 303:
                raise RuntimeError(f"Falha no login ao gerar {filename}.")
            for number, question in enumerate(questions, start=1):
                response = browser.post("/api/chat", json={"message": question})
                reply = (response.get_json(silent=True) or {}).get("reply")
                if response.status_code != 200 or not isinstance(reply, str) or not reply.strip():
                    raise RuntimeError(f"{filename}, interação {number}: HTTP {response.status_code}.")
                parts.extend([f"**Cliente**\n\n{question}", f"**Empório da Música**\n\n{reply}"])
        transcripts[filename] = "\n\n".join(parts) + "\n"
    return transcripts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sudo", action="store_true", help="Executa o Docker com sudo.")
    parser.add_argument("--only", choices=SCENARIOS, help="Gera apenas o arquivo selecionado.")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.worker:
        print(json.dumps(generate_transcripts(args.only), ensure_ascii=False))
        return

    script = Path(__file__).resolve()
    command = ["docker", "compose", "exec", "-T", "app", "python", "-", "--worker"]
    if args.only:
        command.extend(["--only", args.only])
    if args.sudo:
        command.insert(0, "sudo")
    result = subprocess.run(
        command,
        cwd=script.parents[1],
        input=script.read_text(encoding="utf-8"),
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    if result.returncode:
        raise SystemExit(result.returncode)
    transcripts = json.loads(result.stdout)
    expected = {args.only} if args.only else set(SCENARIOS)
    if set(transcripts) != expected:
        raise RuntimeError("O pipeline retornou um conjunto incompleto de conversas.")
    for filename, transcript in transcripts.items():
        output = script.with_name(filename)
        output.write_text(transcript, encoding="utf-8")
        print(output)


if __name__ == "__main__":
    main()
