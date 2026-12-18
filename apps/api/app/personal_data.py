"""Detector simples de dado pessoal no upload (US-050).

So regex: e-mail, CPF (com os digitos verificadores conferidos) e telefone.
Avisa e nao bloqueia: o workspace e de demonstracao e o aviso de privacidade ja
pede para nao subir nada confidencial. Na F8 isto vira guardrail (ADR-002).

Devolve so o tipo e quantas vezes apareceu, nunca o valor: o dado achado nao
vai para a resposta nem para o log.
"""

import re

EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
CPF = re.compile(r"(?<![\d.])(?:\d{3}\.\d{3}\.\d{3}-\d{2}|\d{11})(?![\d-])")
# Telefone com separador ou "+": uma sequencia de digitos solta (pedido, codigo
# de barras) nunca conta. Sem ponto nem virgula como separador, para nao pegar
# versao, valor ou data.
PHONE = re.compile(
    r"(?<![\w.+])(?:\+\d{1,3}[ -]?)?(?:\(\d{2,3}\)[ -]?|\d{2,3}[ -])?\d{3,5}[ -]?\d{4}(?![\w-])"
)


def _valid_cpf(candidate: str) -> bool:
    digits = [int(c) for c in candidate if c.isdigit()]
    if len(set(digits)) == 1:
        return False
    for size in (9, 10):
        total = sum(d * w for d, w in zip(digits[:size], range(size + 1, 1, -1), strict=True))
        check = (total * 10) % 11 % 10
        if check != digits[size]:
            return False
    return True


def _is_phone(candidate: str) -> bool:
    digits = sum(c.isdigit() for c in candidate)
    has_separator = candidate.startswith("+") or any(c in candidate for c in " -()")
    return 10 <= digits <= 13 and has_separator


def detect_personal_data(text: str) -> dict[str, int]:
    """Tipos de dado pessoal achados e quantas vezes: {"email": 2, "cpf": 1}."""
    return anonymize_personal_data(text)[1]


def anonymize_personal_data(text: str) -> tuple[str, dict[str, int]]:
    """O texto com cada dado pessoal trocado pelo tipo ("[email]", "[cpf]",
    "[phone]") e a contagem por tipo (F6-S4, US-079).

    As mesmas regras do detector, na mesma ordem: o e-mail sai primeiro, e um
    CPF valido sai antes do telefone, para nao contar duas vezes. So pega o que
    o regex conhece: nome de pessoa ou endereco continuam no texto, por isso o
    caso candidato ainda passa por um humano antes de entrar no dataset.
    """
    found: dict[str, int] = {}

    def count(kind: str, n: int) -> None:
        if n:
            found[kind] = n

    text, n = EMAIL.subn("[email]", text)
    count("email", n)

    cpfs = [m for m in CPF.finditer(text) if _valid_cpf(m.group(0))]
    count("cpf", len(cpfs))
    for m in reversed(cpfs):
        text = text[: m.start()] + "[cpf]" + text[m.end() :]

    phones = [m for m in PHONE.finditer(text) if _is_phone(m.group(0))]
    count("phone", len(phones))
    for m in reversed(phones):
        text = text[: m.start()] + "[phone]" + text[m.end() :]
    return text, found
