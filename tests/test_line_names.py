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
    ("spp", "LN ARENDS - FOSTRACB", "Arends to FOSTRACB"),
])
def test_an_operators_name_is_put_in_words(market, name, said):
    assert line_names.label(market, name) == said


def test_a_name_the_table_lacks_is_printed_as_the_operator_writes_it():
    assert line_names.label("nyiso", "SOMETHING ELSE") == "SOMETHING ELSE"
    assert line_names.plain("nyiso", "NOWHERE 138 ELSEWHR 138 1") == ""
    assert line_names.full("nyiso", "NOWHERE 138 ELSEWHR 138 1") == "NOWHERE to ELSEWHR, 138 kV"


def test_the_plain_name_comes_first():
    assert line_names.full("nyiso", "DUNWODIE 345 SHORE_RD 345 1") == "one of the two cables from Westchester to Long Island (Dunwoodie to Shore Road, 345 kV)"


def test_neither_cable_from_westchester_is_ever_the_cable():
    first, second = "DUNWODIE 345 SHORE_RD 345 1", "SPRNBRK 345 EGRDNCTR 345 1"
    assert line_names.plain("nyiso", first) == line_names.plain("nyiso", second) == "one of the two cables from Westchester to Long Island"
    assert line_names.label("nyiso", second) == "Sprain Brook to East Garden City, 345 kV"
    assert line_names.plain("nyiso", first, after=True) == "the Dunwoodie cable"
    assert line_names.plain("nyiso", second, after=True) == "the other cable from Westchester to Long Island"
    renamed = "SPRNBRK 345 UNIONHBS 345 1"          # the same cable since NYISO's files took the new name of its far end
    assert line_names.full("nyiso", renamed) == "one of the two cables from Westchester to Long Island (Sprain Brook to Uniondale Hub, 345 kV)"
    for words in [*line_names.PLAIN["nyiso"].values(), *line_names.AFTER["nyiso"].values()]:
        assert "the cable from Westchester" not in words and "the Westchester cable" not in words and "the city's system" not in words


@pytest.mark.parametrize("name,said,after", [
    ("SHORE_RD 345 SHORE_RD 138 1", "a transformer where one of the two cables from Westchester lands", "a transformer where the Dunwoodie cable lands"),
    ("LAKSUCSS 138 SHORE_RD 138 1", "a line inland from where one of the two cables from Westchester lands", "a line inland from where the Dunwoodie cable lands"),
    ("CONED - LIPA", "the total flow allowed from Con Edison's system to Long Island", "the total flow allowed from Con Edison's system to Long Island"),
    ("VNWAGNER 345 LEEDS 345 1", "a line down the Hudson Valley", "a line down the Hudson Valley"),
    ("NOWHERE 138 ELSEWHR 138 1", "", "")])
def test_a_line_named_by_where_the_cable_lands_says_which_cable(name, said, after):
    assert line_names.plain("nyiso", name) == said and line_names.plain("nyiso", name, after=True) == after


def test_every_short_name_has_a_full_one():
    for market, names in line_names.AFTER.items():
        assert set(names) <= set(line_names.PLAIN[market])


def test_every_plain_name_belongs_to_a_line_the_table_can_also_name():
    for market, names in line_names.PLAIN.items():
        for name, words in names.items():
            assert line_names.label(market, name) != name, name
            assert words.split()[0] in ("a", "one", "the", "equipment"), name


def test_a_circuit_from_the_outage_file_reads_as_its_two_ends_and_number():
    assert line_names.circuit("ASTORIAW-ASTORIAG_138_24124L") == "Astoria West to ASTORIAG, 138 kV, circuit 24124L"
    assert line_names.circuit("no pattern here") == "no pattern here"
