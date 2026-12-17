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
    found: dict[str, int] = {}

    def blank(match: re.Match[str]) -> str:
        # O que ja contou sai do texto, para um CPF nao contar tambem como telefone.
        return " " * len(match.group(0))

    emails = EMAIL.findall(text)
    if emails:
        found["email"] = len(emails)
    text = EMAIL.sub(blank, text)

    cpfs = [m for m in CPF.finditer(text) if _valid_cpf(m.group(0))]
    if cpfs:
        found["cpf"] = len(cpfs)
    for m in reversed(cpfs):
        text = text[: m.start()] + blank(m) + text[m.end() :]

    phones = [m for m in PHONE.findall(text) if _is_phone(m)]
    if phones:
        found["phone"] = len(phones)
    return found
