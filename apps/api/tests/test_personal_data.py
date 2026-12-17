"""Detector simples de dado pessoal (US-050). Escritos antes do codigo.

Avisa, nunca bloqueia, e nunca repete o dado: devolve so o tipo e a contagem.
"""

import pytest

from app.personal_data import detect_personal_data


def test_clean_text_has_no_findings() -> None:
    text = "The refund window is 30 days. Order 12345 shipped on 2026-12-01 for R$ 1.234,56."

    assert detect_personal_data(text) == {}


@pytest.mark.parametrize(
    "text",
    ["Contact ana.souza@example.com today", "write to J.Doe+test@mail.example.co.uk."],
)
def test_finds_email(text: str) -> None:
    assert detect_personal_data(text) == {"email": 1}


@pytest.mark.parametrize("cpf", ["529.982.247-25", "52998224725"])
def test_finds_a_valid_cpf_with_or_without_punctuation(cpf: str) -> None:
    assert detect_personal_data(f"Customer CPF {cpf} asked for a refund") == {"cpf": 1}


def test_ignores_11_digits_that_fail_the_cpf_check_digits() -> None:
    # Pedido, codigo de barras, ID: 11 digitos nao bastam.
    assert detect_personal_data("Ticket 12345678901 and 111.111.111-11") == {}


@pytest.mark.parametrize(
    "phone",
    [
        "(11) 98765-4321",
        "+55 11 98765-4321",
        "11 3456-7890",
        "+1 (415) 555-0132",
        "+44 20 7946 0958",
    ],
)
def test_finds_phone_numbers(phone: str) -> None:
    assert detect_personal_data(f"Call me at {phone} after 5pm") == {"phone": 1}


@pytest.mark.parametrize(
    "text",
    [
        "Revenue grew 2026-12-17 by 1,234,567 units",
        "Version 1.2.3.4 released",
        "Between 10:30 and 11:45",
        "Order 12345 of 2026",
    ],
)
def test_dates_versions_and_amounts_are_not_phones(text: str) -> None:
    assert detect_personal_data(text) == {}


def test_counts_each_kind() -> None:
    text = "ana@example.com, bob@example.com\nCPF 529.982.247-25\nPhone (11) 98765-4321"

    assert detect_personal_data(text) == {"email": 2, "cpf": 1, "phone": 1}


def test_a_cpf_is_not_also_counted_as_a_phone() -> None:
    assert detect_personal_data("52998224725") == {"cpf": 1}
