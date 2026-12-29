"""Names of lines in words (ppf.line_names)."""
import json
import re

import pytest

from ppf import config, line_names


@pytest.mark.parametrize("market,name,said", [
    ("nyiso", "DUNWODIE 345 SHORE_RD 345 1 | 25091", "Dunwoodie to Shore Road, 345 kV"),
    ("nyiso", "STEWRTAV 138 VALLYSTR 138 2", "Stewart Avenue to Valley Stream, 138 kV, circuit 2"),
    ("nyiso", "SHORE_RD 345 SHORE_RD 138 1", "Shore Road transformer, 345 to 138 kV"),
    ("nyiso", "CENTRAL EAST - VC | 23330", "Central East interface"),
    ("spp", "XFMR CIMARRON - CIMARRON", "Cimarron transformer, 345 to 138 kV"),
    ("spp", "LN NEBRCTY - SUB3456", "Nebraska City to Sub 3456, 345 kV"),
    ("spp", "LN ARENDS - FOSTRACB", "Arends to FOSTRACB"),
    ("caiso", "30055_GATES1 _500_30060_MIDWAY _500_BR_1 _1 | Base Case", "Gates to Midway, 500 kV"),
    ("caiso", "30790_PANOCHE _230_30900_GATES _230_BR_2 _1", "Panoche to Gates, 230 kV, circuit 2"),
    ("caiso", "22208_EL CAJON_69.0_22408_NOWHERE_69.0_BR_1_1", "El Cajon to NOWHERE, 69 kV"),
    ("caiso", "MIDWAY-KERNPP_230_BR_3_1", "Midway to KERNPP, 230 kV, circuit 3"),
    ("caiso", "24801_DEVERS _500_24804_DEVERS _230_XF_1 _P", "Devers transformer, 500 to 230 kV"),
    ("caiso", "30900_GATES _230_30055_GATES1 _500_XF_12_P", "Gates transformer, 500 to 230 kV, bank 12"),
    ("caiso", "22468_MIGUEL _500_22472_MIGUELMP_ 1.0_XF_80", "Miguel transformer, 500 kV, bank 80"),
    ("caiso", "6110_COI_N-S | Base Case", "California-Oregon Intertie, north to south"),
    ("caiso", "OMS 9076082 ELD-MHV_NG", "OMS 9076082 ELD-MHV_NG"),
    ("caiso", "6410_CP1_NG | Base Case", "Path 26, Control Point 1"),
    ("caiso", "7820_TL 230S_OVERLOAD_NG", "Imperial Valley to El Centro, 230 kV, a limit on several lines"),
    ("caiso", "30763_Q0577SS _230_30765_LOSBANOS_230_BR_1 _1", "Quinto to Los Banos, 230 kV"),
    ("caiso", "37585_TRCY PMP_230_30625_TESLA D _230_BR_1 _1", "Tracy Pump to Tesla, 230 kV"),
])
def test_an_operators_name_is_put_in_words(market, name, said):
    assert line_names.label(market, name) == said


@pytest.mark.parametrize("name,said", [
    ("NOB_ITC import", "NOB_ITC import (Nevada-Oregon border)"),
    ("MALIN500_ISL import", "MALIN500_ISL import (Malin, at the Oregon border)"),
    ("SRP_SYSTEM_ITC export | SRP_SYSTEM_ITC", "SRP_SYSTEM_ITC export (Salt River Project)"),
    ("PACE_PATHC_ITC import", "PACE_PATHC_ITC import (PacifiCorp East)"),
    ("IPCO_ID-NW_ITC import", "IPCO_ID-NW_ITC import (Idaho Power)"),
    ("SOMEWHERE_ITC import", "SOMEWHERE_ITC import"),
    ("CISO_NET_ITC import", "CISO_NET_ITC import (all of California ISO's trade in the wider western market)"),
])
def test_a_limit_at_a_tie_keeps_its_name_and_says_what_is_on_the_other_side(name, said):
    assert line_names.label("caiso", name) == said


def test_a_name_the_table_lacks_is_printed_as_the_operator_writes_it():
    assert line_names.label("nyiso", "SOMETHING ELSE") == "SOMETHING ELSE"
    # a station of its own that joins Niagara's lines at Packard, so it can't be printed as Niagara
    assert line_names.label("nyiso", "NIAGB130 115 PACKARD 115 1") == "NIAGB130 to Packard, 115 kV"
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


def test_a_limit_set_for_an_outage_is_called_that_and_the_outage_is_not_blamed():
    assert line_names.plain("caiso", "OMS_19695948_DEV_RDB_ALIS | Base Case") == "a limit set for an outage"
    assert line_names.full("caiso", "OMS_19695948_DEV_RDB_ALIS") == "a limit set for an outage (OMS_19695948_DEV_RDB_ALIS)"
    assert line_names.plain("caiso", "30790_PANOCHE _230_30900_GATES _230_BR_2 _1") != "a limit set for an outage"


def test_californias_plain_names():
    assert line_names.full("caiso", "6110_COI_N-S") == "the lines that bring power in from Oregon (California-Oregon Intertie, north to south)"
    three = ["30060_MIDWAY _500_24156_VINCENT _500_BR_1 _3", "30060_MIDWAY _500_24156_VINCENT _500_BR_2 _3", "30060_MIDWAY _500_29402_WIRLWIND_500_BR_1 _1"]
    assert {line_names.plain("caiso", n) for n in three} == {"one of the three main lines between northern and southern California"}
    # another section of the same line reads the same
    assert line_names.plain("caiso", "30060_MIDWAY _500_24156_VINCENT _500_BR_2 _2") == line_names.plain("caiso", three[1])


def test_the_lines_between_north_and_south_and_the_ones_from_oregon_are_told_apart():
    path = ["30060_MIDWAY _500_24156_VINCENT _500_BR_1 _3", "30060_MIDWAY _500_29402_WIRLWIND_500_BR_1 _1 | Base Case", "6410_CP1_NG"]
    assert {line_names.group("caiso", n) for n in path} == {"north_south"} and line_names.group("caiso", "6110_COI_N-S | Base Case") == "oregon"
    assert line_names.group("caiso", "6410_CP7_NG") is None and line_names.group("spp", "XFMR CIMARRON - CIMARRON") is None


def test_every_market_whose_lines_are_named_has_its_tables():
    from ppf import causes_study
    for market in causes_study.MARKETS:
        assert market in line_names.STATIONS and market in line_names.PLAIN and market in line_names.AFTER


def test_a_circuit_from_the_outage_file_reads_as_its_two_ends_and_number():
    assert line_names.circuit("ASTORIAW-ASTORIAG_138_24124L") == "Astoria West to ASTORIAG, 138 kV, circuit 24124L"
    assert line_names.circuit("no pattern here") == "no pattern here"


@pytest.mark.parametrize("name,said", [
    # the way SPP's market monitor writes the same lines in its reports on fall 2024, on 2024 and on winter 2025
    ("LN CHAR_CK - WATFORD", "Charlie Creek to Watford City"),
    ("LN LEEDS2 - PLESNTLK", "Leeds to Pleasant Lake"),
    ("LN ANITA - ANTA_TP", "Anita to Anita Tap"),
    ("LN BRADDCTR - MRYVL_SJ", "Braddyville to Maryville, 161 kV"),
    ("LN MOB - OVER", "Moberly to Overton"),
    ("LN ANADARKO - SW_STA", "Anadarko to SW Station"),
])
def test_spp_lines_are_written_the_way_its_monitor_writes_them(name, said):
    assert line_names.label("spp", name) == said


def test_a_line_that_ends_in_two_places_is_described_by_both():
    """NYISO's files have called East Garden City's 138 kV side Stewart Avenue since April 2025."""
    assert line_names.plain("nyiso", "STEWRTAV 138 VALLYSTR 138 2") == "a line from central Nassau County to Valley Stream"
    assert line_names.plain("spp", "SPSNMTIES (several lines)") == "the lines into southeastern New Mexico"


@pytest.mark.parametrize("name,said", [
    ("PAWNEE_SPRUCE_1 PAWNEE 345 CALAVERS 345", "Pawnee to Calaveras, 345 kV"),
    ("PAWNEE_SPRUCE_1 PAWNEE 345 CALAVERS 345 | DELMSAN5", "Pawnee to Calaveras, 345 kV"),
    ("SANDCR_AT1 SANDCR 138 SANDCR 69", "Sandy Creek transformer, 138 to 69 kV"),
    ("EXCSW_MR1L EXCSW 1 EXCSW 138", "EXCSW transformer, 138 kV side"),          # one of its three windings: 1 kV is the middle point of the model
    ("YELWJCKT_PS_1 YELWJCKT 138 YELWJCKT 138", "YELWJCKT, 138 kV"),               # a device at one station
    ("NODEAL_1 AAA 138 BBB 69", "AAA to BBB, 138 to 69 kV"),
    ("WESTEX", "West Texas Export, a limit on a group of lines"),
    ("NE_LOB | BASE CASE", "North Edinburg to Lobo, a limit on a group of lines"),
    ("NOGTC", "NOGTC, a limit on a group of lines"),             # one that no source read here spells out stays as ERCOT writes it
])
def test_a_limit_in_texas_reads_as_its_two_ends(name, said):
    assert line_names.label("ercot", name) == said


@pytest.mark.parametrize("name,said", [
    # ERCOT's monthly operations reports print a limit's code in one table and the full names of its two ends in another
    ("CKT_943_1 LYTTON_S 138 PILOT 138", "Lytton Springs to Pilot Knob, 138 kV"),
    ("STPWAP39_1 STP 345 WAP 345", "South Texas Project to W.A. Parish, 345 kV"),
    ("STPELM27_1 STP 345 ELMCREEK 345", "South Texas Project to Elmcreek, 345 kV"),
    ("260_A_1 JEWET 345 SNG 345", "Jewett to Singleton, 345 kV"),
    ("CKT_1027_1 DUNLAP 138 DECKER 138", "Dunlap to Decker, 138 kV"),
    ("6471__A MGSES 138 MCDLD 138", "Morgan Creek to Forest Creek, 138 kV"),
    ("RYSSW_FMR2 RYSSW 138 RYSSW 69", "Royse Switch transformer, 138 to 69 kV"),
    ("MDSSW_MR1L MDSSW 1 MDSSW 138", "Midessa South transformer, 138 kV side"),
    ("1661__A RRNES 138 RNDRK 138", "Round Rock Northeast to Round Rock, 138 kV"),
    ("MCN_MCN_1 MCNEIL_ 138 MCNEIL 138", "McNeil to McNeil (Austin Energy), 138 kV"),      # two substations with one name
    ("915__E CMBSW 138 DCDAM 138", "Carmichael Bend to Decordova Dam, 138 kV"),            # the line the monitor names in February 2021
    ("805__A DCSES 138 CMBSW 138", "Decordova to Carmichael Bend, 138 kV"),                # and the one beside it, at the plant
    ("BENTS_FRTER_1B_1 FRONTERA 138 S_MISSIN 138", "Frontera to South Mission, 138 kV"),
    ("E_PASP", "South Texas Export (Pawnee to Spruce), a limit on a group of lines"),
    ("I_KALO", "South Texas Import (Katoen to Lon Hill), a limit on a group of lines"),
    ("ZAPSTR", "Zapata to Starr, a limit on a group of lines"),
])
def test_texas_codes_read_the_way_ercots_monthly_reports_spell_them(name, said):
    assert line_names.label("ercot", name) == said


def test_texas_lines_say_where_they_run():
    assert line_names.full("ercot", "CKT_943_1 LYTTON_S 138 PILOT 138 | DLYTBLU8") == "a line southeast of Austin (Lytton Springs to Pilot Knob, 138 kV)"
    assert line_names.plain("ercot", "N_TO_H") == "the limit on power flowing into Houston from the north"
    # a line and its twin, or the two sides of one transformer, read the same
    for one, other in (("OB_WAP98_A WAP 345 OB 345", "OB_WAP99_A WAP 345 OB 345"), ("RNKSW_MR1L RNKSW 1 RNKSW 138", "RNKSW_MR2L RNKSW 1 RNKSW 138"),
                       ("260_A_1 JEWET 345 SNG 345", "240__A JEWET 345 SNG 345")):
        assert line_names.plain("ercot", one) == line_names.plain("ercot", other) != ""


def test_texass_lines_around_houston_and_austin_are_counted_together():
    group = lambda name: line_names.group("ercot", name)        # noqa: E731
    assert {group(x) for x in ("N_TO_H", "260_A_1 JEWET 345 SNG 345", "STPWAP39_1 STP 345 WAP 345", "CKT_3124_1 STP 345 HLJ 345", "DOWOAS18_A DOW 345 OAS 345")} == {"houston"}
    assert {group(x) for x in ("CKT_943_1 LYTTON_S 138 PILOT 138", "MCN_MCN_1 MCNEIL_ 138 MCNEIL 138", "CKT_1027_1 DUNLAP 138 DECKER 138", "CKT_979_1 MAGPLANT 138 NORTHLAN 138", "1661__A RRNES 138 RNDRK 138")} == {"austin"}
    assert group("STPELM27_1 STP 345 ELMCREEK 345") is None and group("50__A JEWET 345 BBSES 345") is None


def test_every_line_on_texass_page_is_spelled_out_and_placed():
    """A code left on the page would be one no source read here explains, and a reader could not look it up."""
    page = json.loads((config.ROOT / "site" / "data" / "causes" / "ercot.json").read_text(encoding="utf-8"))
    lines = [x for e in page["events"] for x in [*e["lines"], *([e["second"]] if (e["second"] or {}).get("settled") else [])]] + page["lines"]
    codes = {w for x in lines for w in re.findall(r"\b[A-Z][A-Z0-9_]{2,}\b", x["label"])}
    assert len(lines) > 50 and codes <= {"EHV"}         # "Odessa EHV" is the station's name
    assert not [x["label"] for x in lines if not x["plain"]]
