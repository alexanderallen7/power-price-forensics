"""Names of lines in words (ppf.line_names)."""
import pytest

from ppf import line_names


@pytest.mark.parametrize("market,name,said", [
    ("nyiso", "DUNWODIE 345 SHORE_RD 345 1 | 25091", "Dunwoodie to Shore Road, 345 kV"),
    ("nyiso", "STEWRTAV 138 VALLYSTR 138 2", "Stewart Avenue to Valley Stream, 138 kV, circuit 2"),
    ("nyiso", "SHORE_RD 345 SHORE_RD 138 1", "Shore Road transformer, 345 to 138 kV"),
    ("nyiso", "CENTRAL EAST - VC | 23330", "Central East interface"),
    ("spp", "XFMR CIMARRON - CIMARRON", "Cimarron transformer, 345 to 138 kV"),
    ("spp", "LN NEBRCTY - SUB3456", "Nebraska City to Sub 3456, 345 kV"),
    ("spp", "LN ARENDS - FOSTRACB", "ARENDS to FOSTRACB"),
])
def test_an_operators_name_is_put_in_words(market, name, said):
    assert line_names.label(market, name) == said


def test_a_name_the_table_lacks_is_printed_as_the_operator_writes_it():
    assert line_names.label("nyiso", "SOMETHING ELSE") == "SOMETHING ELSE"
    assert line_names.plain("nyiso", "NOWHERE 138 ELSEWHR 138 1") == ""
    assert line_names.full("nyiso", "NOWHERE 138 ELSEWHR 138 1") == "NOWHERE to ELSEWHR, 138 kV"


def test_the_plain_name_comes_first():
    assert line_names.full("nyiso", "DUNWODIE 345 SHORE_RD 345 1") == "the cable from Westchester to Long Island (Dunwoodie to Shore Road, 345 kV)"


def test_every_plain_name_belongs_to_a_line_the_table_can_also_name():
    for market, names in line_names.PLAIN.items():
        for name, words in names.items():
            assert line_names.label(market, name) != name, name
            assert words.split()[0] in ("a", "the", "equipment"), name


def test_a_circuit_from_the_outage_file_reads_as_its_two_ends_and_number():
    assert line_names.circuit("ASTORIAW-ASTORIAG_138_24124L") == "Astoria West to ASTORIAG, 138 kV, circuit 24124L"
    assert line_names.circuit("no pattern here") == "no pattern here"
