"""Words that make two similar questions ask for different things."""
import unicodedata

from asa_common.contrast import contrasts, negations


def test_negation_signature():
    assert negations("X là gì") == frozenset()
    assert negations("X Không Phải là gì") == frozenset({"không phải"})
    assert negations("It isn't X, and not Y; no way") == frozenset({"n't", "not", "no"})
    assert negations("nothing, note, cannot") == frozenset({"cannot"})  # word boundaries only


def test_contrast_signature():
    assert contrasts("Đèn ĐỎ là gì") == frozenset({"do"})
    assert contrasts(unicodedata.normalize("NFD", "đèn đỏ")) == frozenset({"do"})
    assert contrasts("den do") == contrasts("đèn đỏ")
    assert contrasts("den do") != contrasts("den xanh")
    assert contrasts("tôi là ai") == frozenset()          # "tôi" is not "tối"
    assert contrasts("buổi tối") == frozenset({"toi"})
    assert contrasts("bên trái") != contrasts("bên phải")
    assert contrasts("số lớn nhất") != contrasts("số bé nhất")
    assert contrasts("what is it to do") == frozenset()   # English words, not "ít", "to", "đỏ"
    assert contrasts("is it hot") != contrasts("is it cold")
    assert contrasts("hotel, address") == frozenset()     # word boundaries only
