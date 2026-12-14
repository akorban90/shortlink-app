import pytest

from app.codes import ALPHABET, CODE_LENGTH, generate_code, is_valid_code, validate_url


def test_generate_code_length_and_alphabet():
    code = generate_code()
    assert len(code) == CODE_LENGTH
    assert all(c in ALPHABET for c in code)


def test_generate_code_is_random():
    assert len({generate_code() for _ in range(1000)}) == 1000


@pytest.mark.parametrize("code,ok", [("abc123X", True), ("", False), ("a/b", False), ("x" * 33, False)])
def test_is_valid_code(code, ok):
    assert is_valid_code(code) is ok


@pytest.mark.parametrize("url", ["https://example.com", "http://example.com/a?b=c", "  https://x.io  "])
def test_validate_url_accepts(url):
    assert validate_url(url) == url.strip()


@pytest.mark.parametrize(
    "url", ["", "example.com", "ftp://example.com", "javascript:alert(1)", "https://", "https://a.io/" + "x" * 2048]
)
def test_validate_url_rejects(url):
    with pytest.raises(ValueError):
        validate_url(url)
