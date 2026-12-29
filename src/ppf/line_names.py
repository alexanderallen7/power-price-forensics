"""Readable names for the lines the operators list by abbreviation.

`label` turns an operator's name into words: "DUNWODIE 345 SHORE_RD 345 1" becomes "Dunwoodie to Shore
Road, 345 kV". `plain` says what the line is or where it runs for a reader who does not know the station
names, for the lines that carried a real share of one of the biggest events. An abbreviation that is not
in the tables below is printed as the operator writes it.

Two 345 kV cables run from Westchester to Long Island: Dunwoodie to Shore Road, which NYISO's files also
call Y50, and Sprain Brook to East Garden City, called Y49. No name here may read as if there were one.

The places come from the monitors' reports where they name the line, from the owner and voltage in SPP's
own files, from California ISO's list of the lines it runs, and from the towns the stations are named for. Every
California station name here is in that list, apart from Las Aguilas and Tracy Pump, which the monitor's
reports name, and so are the neighbors on the other side of its ties.
"""
from __future__ import annotations

import re

from .ingest.caiso_causes import is_tie_limit, set_for_outage

STATIONS = {
    "nyiso": {
        "ADIRNDCK": "Adirondack", "ALCOA_PA": "Alcoa", "ASTANNEX": "Astoria Annex", "ASTORIAE": "Astoria East", "ASTORIAW": "Astoria West",
        "ATHENS": "Athens", "BARRETT": "Barrett", "BORDRCTY": "Border City", "BUCHAN_N": "Buchanan North", "BUCHAN_S": "Buchanan South",
        "BUFAL129": "Buffalo Station 129", "BUFALO78": "Buffalo Station 78", "CARLPLCE": "Carle Place",
        "CHESTROR": "Chester", "CLRKSCRN": "Clarks Corners", "CODINGTN": "Coddington", "COLTON": "Colton", "COOPERS": "Coopers Corners",
        "CORONA": "Corona", "CRICKVLY": "Cricket Valley", "DOLSONAV": "Dolson Avenue", "DUNWODIE": "Dunwoodie",
        "E13THSTA": "East 13th Street", "E179THST": "East 179th Street", "EFISHKIL": "East Fishkill",
        "EGRDNCTR": "East Garden City", "EGRDNCTY": "East Garden City", "ELWOOD": "Elwood", "FARMGTN": "Farmington", "FARRAGUT": "Farragut", "FLATROCK": "Flat Rock",
        "FOXHILLS": "Fox Hills", "FREEPORT": "Freeport", "FRESHKLS": "Fresh Kills", "GARDNVLB": "Gardenville",
        "GLENWDGT": "Glenwood gas turbines", "GLENWOOD": "Glenwood", "GOETHALS": "Goethals", "GORDONRD": "Gordon Road",
        "GOWANUS": "Gowanus", "GRASRIVR": "Grass River", "GREENBSH": "Greenbush", "GREENLWN": "Greenlawn", "GREENWD": "Greenwood",
        "HARSNRAD": "Harrison Radiator", "HELLGATE": "Hell Gate", "HINMAN": "Hinman", "HUNTLEY": "Huntley",
        "HURLYAVE": "Hurley Avenue", "KENTAVE": "Kent Avenue", "LAFAYTTE": "Lafayette", "LADENTWN": "Ladentown", "LAKSUCSS": "Lake Success",
        "LEEDS": "Leeds", "LINDN_CG": "Linden Cogen", "LOVETT": "Lovett", "LOWVILLE": "Lowville",
        "MALVERNE": "Malverne", "MEYER": "Meyer", "MIDDLETP": "Middletown Tap",
        "MONTRFL": "Montour Falls", "MOSES": "Moses", "MOTTHAVN": "Mott Haven", "N.SCTLND": "New Scotland",
        "NEWBRDGE": "Newbridge Road", "NIAGARA": "Niagara", "NRTHPORT": "Northport",
        "OAKWOOD": "Oakwood", "PACKARD": "Packard", "PILGRIM": "Pilgrim", "PLSNTVLE": "Pleasantville", "PLSNTVLY": "Pleasant Valley", "PORTER": "Porter",
        "PULASKLI": "Pulaski", "RAINEY": "Rainey", "RAMAPO": "Ramapo", "REGENRON": "Regeneron", "ROCKTVRN": "Rock Tavern",
        "ROSETON": "Roseton", "ROSLYN": "Roslyn", "ROTTRDAM": "Rotterdam", "S.PERRY": "South Perry", "SHOEMAKR": "Shoemaker",
        "SHORE_RD": "Shore Road", "SPRNBRK": "Sprain Brook", "STEWRTAV": "Stewart Avenue",      # East Garden City's 138 kV side since April 2025
        "STONCREK": "Stony Creek",
        "SYOSSET": "Syosset", "TAYLORVL": "Taylorville",
        "UNIONDHB": "Uniondale Hub", "UNIONHBS": "Uniondale Hub",       # East Garden City's name since 2025
        "VALLYSTR": "Valley Stream",
        "VERNON": "Vernon", "VNWAGNER": "Van Wagner", "W49TH_ST": "West 49th Street", "WATERSRD": "Waters Road",
        "WETHSRFD": "Wethersfield", "WHEMPSTD": "West Hempstead", "WILLWBRK": "Willowbrook", "WOOD_ST": "Wood Street",
    },
    "spp": {
        "70_BLUF": "70th and Bluff",
        "ANADARKO": "Anadarko", "ANITA": "Anita", "ANTA_TP": "Anita Tap", "ARCAD7": "Arcadia", "ARENDS": "Arends", "ARSENAL": "Arsenal", "AUR1241": "Aurora", "AXTELL1": "Axtell", "BRADDCTR": "Braddyville",
        "CAMBRIG": "Cambridge", "CHAR_CK": "Charlie Creek", "CIMARRON": "Cimarron", "CIRC": "Circle", "CKHAL": "Czech Hall", "CLIFTO1": "Clifton", "CONCOR3": "Concordia", "CONWAY": "Conway",
        "COOPER": "Cooper", "DOBSON": "Dobson",
        "DRAPR1": "Draper", "DVISN": "Division", "EAST2": "East", "EASTTOWN": "Eastowne", "FAIRBURY": "Fairbury", "FPLSWTCH": "FPL Switch", "FTSMTH": "Fort Smith",
        "GANO": "Gano", "GRIFFIN7": "Griffin", "GRISLD1": "Grand Island", "HARBINE": "Harbine", "HAWTHORN": "Hawthorn", "HICKMAN": "Hickman", "HOYT": "Hoyt",
        "IATAN": "Iatan", "IDALIA": "Idalia", "JEFF": "Jeffrey", "JONES_KA": "Jones", "KIRBY_SU": "Kirby",
        "LACYGNE": "La Cygne", "LAW_ES": "Lawton Eastside", "LEEDS2": "Leeds", "LBRTYST5": "Liberty", "MCCOOK1": "McCook", "MCWILLIE": "McWillie", "MDWST": "Midwest", "MIDJ": "Midland Junction",
        "MOB": "Moberly", "MONETT": "Monett", "MUSKOGEE": "Muskogee", "NORFORK": "Norfork", "OKLAUNIO": "Oklaunion", "ONETA": "Oneta", "OVER": "Overton", "PECULIA7": "Peculiar", "PLESNTLK": "Pleasant Lake",
        "RENO": "Reno", "RIVRSIDE": "Riverside", "SEGUIN": "Seguin", "SEQUOYAH": "Sequoyah", "SHAYS": "Shays", "SOUTHTWN": "Southtown", "SUB1214": "Sub 1214", "SWEETWT6": "Sweetwater", "SW_STA": "SW Station",
        "WATFORD": "Watford City", "WDWRD1": "Woodward", "WHEELER": "Wheeler", "WILKES": "Wilkes",
        "MRYVL_SJ": "Maryville", "MSTNG1": "Mustang", "MULGRE2": "Mullergren", "NEBRCTY": "Nebraska City",
        "NOWST1": "Northwest", "PECAN1": "Pecan Creek", "QUAIL": "Quail Creek", "REDEL5": "Redel",
        "SEMINOLE": "Seminole", "SHEFFLD1": "Sheffield", "SKYLN": "Skyline", "SPERVI1": "Spearville", "ST_JOE": "St. Joseph",
        "STERLING": "Sterling", "STILWELL": "Stilwell", "SUB974": "Sub 974", "SUB975": "Sub 975",
        "SUB1226": "Sub 1226", "SUB1263": "Sub 1263", "SUB1280": "Sub 1280", "SUB3456": "Sub 3456", "SWEETW4": "Sweetwater",
        "TEKAMHO": "Tekamah", "T_BRMGHM": "Birmingham", "TOLKSUB": "Tolk", "VIOLA7": "Viola",
    },
    "caiso": {
        "ADRA TAP": "Adera Tap", "ANTELOPE": "Antelope", "ARVIN": "Arvin", "ATLANTC": "Atlantic", "BARRE": "Barre", "BAY BLVD": "Bay Boulevard",
        "BELLOTA": "Bellota", "BIG CRK1": "Big Creek 1", "BIG CRK3": "Big Creek 3", "BIG CRK4": "Big Creek 4", "BORDEN": "Borden",
        "BRDSLDNG": "Birds Landing", "BRIGHTON": "Brighton", "CARBOU M": "Caribou", "CARIBOU": "Caribou", "CAYETANO": "Cayetano", "CHINO": "Chino",
        "CLAYTN": "Clayton", "CLER LKE": "Clear Lake", "CLVRDLJT": "Cloverdale Junction", "COBURN": "Coburn", "COLRIVER": "Colorado River",
        "COLSTJT": "Columbia Steel Junction", "CONTRL": "Control", "CONTROL": "Control", "CORTINA": "Cortina", "COTTNWD": "Cottonwood",
        "DAIRYLND": "Dairyland", "DELEVAN": "Delevan", "DEVERS": "Devers", "DIABLO": "Diablo", "DOUBLTTP": "Doublet Tap", "DRUM": "Drum",
        "DS AMIGO": "Dos Amigos", "EGLE RCK": "Eagle Rock", "EL CAJON": "El Cajon", "ELDORDO": "Eldorado", "ENCINA": "Encina",
        "ESCNDIDO": "Escondido", "ETIWANDA": "Etiwanda", "EXCHEQUR": "Exchequer", "FRIARS": "Friars", "GATES": "Gates", "GATES1": "Gates",
        "GATES2": "Gates", "GREGG": "Gregg", "HENRETTA": "Henrietta", "HENRIETA": "Henrietta", "HENRITTA": "Henrietta", "HENTAP1": "Henrietta Tap",
        "HERNDON": "Herndon", "HPLND JT": "Hopland Junction", "IMPRLVLY": "Imperial Valley", "INYO": "Inyo", "INYO SCE": "Inyo", "IVANPAH": "Ivanpah",
        "J.HINDS": "Julian Hinds", "J.HINDS2": "Julian Hinds", "KASSONJ2": "Kasson Junction", "KINGSBRG": "Kingsburg", "KONOCTI6": "Konocti",
        "KRAMER": "Kramer", "LAGUBELL": "Laguna Bell", "LAKEVILE": "Lakeville", "LASAGUIL": "Las Aguilas", "LE GRAND": "Le Grand",
        "LKWD_JCT": "Lakewood Junction", "LOS BANS": "Los Banos", "LOSBANOS": "Los Banos", "LOSBNS": "Los Banos", "LOSCOCHS": "Los Coches",
        "LS ESTRS": "Los Esteros", "LS PSTAS": "Las Positas", "LUGO": "Lugo", "MAGUNDEN": "Magunden", "MALIN": "Malin", "MANTECA": "Manteca",
        "MELONES": "Melones", "METCALF": "Metcalf", "MIDWAY": "Midway", "MIGUEL": "Miguel", "MIRAGE": "Mirage", "MIRALOM": "Mira Loma",
        "MIRALOMA": "Mira Loma", "MONTAVIS": "Monta Vista", "MORAGA": "Moraga", "MORROBAY": "Morro Bay", "MOSSLAND": "Moss Landing",
        "MOSSLD": "Moss Landing", "MUSTANGS": "Mustang", "N.GILA": "North Gila", "NEENACH": "Neenach", "NEWARK": "Newark", "OLD TOWN": "Old Town",
        "OTAYMESA": "Otay Mesa", "PANOCHE": "Panoche", "PARDEE": "Pardee", "PASTORIA": "Pastoria", "PEABODY": "Peabody", "PENSQTOS": "Penasquitos",
        "PITSBRG": "Pittsburg", "PITSBURG": "Pittsburg", "POE": "Poe", "Q0577SS": "Quinto", "RECTOR": "Rector", "REDBLUFF": "Red Bluff",
        "RIO OSO": "Rio Oso", "ROUND MT": "Round Mountain", "S.CLARA": "Santa Clara", "S.ONOFRE": "San Onofre", "SANGER": "Sanger",
        "SANLUSRY": "San Luis Rey", "SERRANO": "Serrano", "SILVERGT": "Silvergate", "SPRINGVL": "Springville", "SUNCREST": "Suncrest",
        "SYCAMORE": "Sycamore Canyon", "SYLMAR S": "Sylmar", "TABLE MT": "Table Mountain", "TABLMTN": "Table Mountain", "TAFT": "Taft",
        "TAFT 1": "Taft", "TALEGA": "Talega", "TESLA": "Tesla", "TESLA C": "Tesla", "TESLA D": "Tesla", "TESLA E": "Tesla", "TRACY": "Tracy",
        "TRCY PMP": "Tracy Pump", "TULUCAY": "Tulucay", "VACA-DIX": "Vaca-Dixon", "VALLEYSC": "Valley", "VASONA": "Vasona", "VESTAL": "Vestal",
        "VICTOR": "Victor", "VICTORVL": "Victorville", "VILLA PK": "Villa Park", "VINCENT": "Vincent", "WARNERVL": "Warnerville", "WILSON": "Wilson",
        "WINDHUB": "Windhub", "WIRLWIND": "Whirlwind", "WSTLYSMD": "Westley",
    },
    # The stations of the lines the monitor names in its report on 2021. Its spelling is used.
    "ercot": {
        "CALAVERS": "Calaveras", "CMBSW": "Carmichael Bend", "DCSES": "Decordova Dam", "FPPYD1": "Fayette Plant", "PAWNEE": "Pawnee",
        "SANDCR": "Sandy Creek", "WINCHES": "Winchester",
    },
}
# SPP's line list carries no voltage. These are the ones its files give when the line is a contingency.
SPP_KV = {
    "LN BRADDCTR - MRYVL_SJ": "161", "LN CIMARRON - CKHAL": "138", "LN CONWAY - KIRBY_SU": "115",
    "LN DRAPR1 - MDWST": "138", "LN DVISN - MSTNG1": "138", "LN EASTTOWN - IATAN": "345", "LN GRISLD1 - SWEETW4": "345",
    "LN HICKMAN - STILWELL": "161", "LN HOYT - JEFF": "345", "LN LACYGNE - STILWELL": "345",
    "LN MULGRE2 - SPERVI1": "230", "LN NEBRCTY - SUB3456": "345", "LN QUAIL - SKYLN": "138", "LN REDEL5 - STILWELL": "161",
    "LN SUB1263 - SUB1280": "161", "LN LBRTYST5 - T_BRMGHM": "161", "XFMR ARCAD7 - ARCAD7": "345 to 138",
    "XFMR CIMARRON - CIMARRON": "345 to 138", "XFMR EASTTOWN - EASTTOWN": "345 to 161", "XFMR MIDJ - MIDJ": "230 to 115",
    "XFMR LAW_ES - LAW_ES": "345 to 138", "XFMR NOWST1 - NOWST1": "345 to 138", "XFMR SEMINOLE - SEMINOLE": "345 to 138", "XFMR PECAN1 - PECAN1": "345 to 161",
}
INTERFACES = {"CENTRAL EAST - VC": "Central East interface", "CONED - LIPA": "ConEd to LIPA interface",
              "SPR/DUN-SOUTH": "Sprain Brook and Dunwoodie South interface",
              "NDEX (several lines)": "NDEX, a limit on several lines", "SPSNMTIES (several lines)": "SPSNMTIES, a limit on several lines",
              "6110_COI_N-S": "California-Oregon Intertie, north to south", "6110_COI_S-N": "California-Oregon Intertie, south to north",
              "7820_TL 230S_OVERLOAD_NG": "Imperial Valley to El Centro, 230 kV, a limit on several lines"}
# ERCOT's limits on a group of lines, which its files name without a station. The names are from the tables of the monitor's reports
# on 2021 and 2022, matched by how many times each limit was full in the year: 22,413 of PNHNDL against 22,416 for Panhandle.
TEXAS_AREAS = {"BEARKT": "Bearkat", "CULBSN": "Culberson", "EASTEX": "East Texas", "MCCAMY": "McCamey", "NELRIO": "Nelson Sharpe to Rio Hondo",
               "NE_LOB": "North Edinburg to Lobo", "N_TO_H": "North to Houston", "PIGSOL": "Pigcreek to Solstice", "PNHNDL": "Panhandle", "REDTAP": "Red Tap",
               "RV_RH": "Raymondville to Rio Hondo", "TRDWEL": "Treadwell", "VALEXP": "Valley Export", "WESTEX": "West Texas Export", "WHARTN": "Wharton County",
               "WILBRN": "Williamson to Burnet"}
PATH_26 = re.compile(r"6410_CP(\d+)_NG")

# What is on the other side of a tie into California ISO's market, by the start of the limit's name. The first ones are
# places where power is scheduled in or out, and the rest are the utilities that trade in the wider western market.
ACROSS = {
    "CISO_NET": "all of California ISO's trade in the wider western market",
    "NOB": "Nevada-Oregon border", "MALIN500": "Malin, at the Oregon border", "COTPISO": "California-Oregon Transmission Project",
    "PALOVRDE": "Palo Verde, in Arizona", "NORTHGILA500": "North Gila, in Arizona", "ELDORADO": "Eldorado, in Nevada", "MEAD": "Mead, in Nevada",
    "MERCHANT": "Merchant, in Nevada", "PARKER": "Parker, on the Colorado River", "BLYTHE": "Blythe, on the Colorado River",
    "SUMMIT": "Summit, at the Nevada border", "IPPDCADLN": "Adelanto, on the line from Utah", "IPPUTAH": "the Utah end of the line to Adelanto",
    "AVA": "Avista", "AZPS": "Arizona Public Service", "BANC": "Balancing Authority of Northern California", "BPA": "Bonneville Power Administration",
    "BPANET": "Bonneville Power Administration", "BPAT": "Bonneville Power Administration", "EPE": "El Paso Electric", "IPCO": "Idaho Power",
    "LADWP": "Los Angeles Department of Water and Power", "NEVP": "NV Energy", "NWMT": "NorthWestern Energy", "PACE": "PacifiCorp East",
    "PACW": "PacifiCorp West", "PGE": "Portland General Electric", "PNM": "Public Service Company of New Mexico", "PSEI": "Puget Sound Energy",
    "SRP": "Salt River Project", "TEPC": "Tucson Electric Power", "TID": "Turlock Irrigation District", "TPU": "Tacoma Power",
    "WALC": "Western Area Power Administration, Desert Southwest",
}

PLAIN = {
    "nyiso": {
        "DUNWODIE 345 SHORE_RD 345 1": "one of the two cables from Westchester to Long Island",
        "SPRNBRK 345 EGRDNCTR 345 1": "one of the two cables from Westchester to Long Island",
        "SPRNBRK 345 UNIONHBS 345 1": "one of the two cables from Westchester to Long Island",
        "CENTRAL EAST - VC": "the main path from central New York to the Albany area",
        "CONED - LIPA": "the total flow allowed from Con Edison's system to Long Island",
        "PORTER 230 ROTTRDAM 230 1": "a line from the Utica area to Schenectady",
        "GORDONRD 230 ROTTRDAM 230 1": "a line just outside Schenectady",
        "CHESTROR 138 SHOEMAKR 138 1": "a line in Orange County, west of the Hudson",
        "VNWAGNER 345 LEEDS 345 1": "a line down the Hudson Valley",
        "PLSNTVLY 345 LEEDS 345 1": "a line down the Hudson Valley",
        "BUCHAN_S 345 LOVETT 345 1": "a line across the Hudson into Westchester",
        "GREENBSH 115 REGENRON 115 1": "a line across the river from Albany",
        "GRASRIVR 115 MOSES 115 1": "a line near Massena, on the St. Lawrence",
        "ALCOA_PA 115 GRASRIVR 115 1": "a line near Massena, on the St. Lawrence",
        "MOTTHAVN 345 DUNWODIE 345 1": "a cable from Westchester into the Bronx",
        "SHORE_RD 345 SHORE_RD 138 1": "a transformer where one of the two cables from Westchester lands",
        "LAKSUCSS 138 SHORE_RD 138 1": "a line inland from where one of the two cables from Westchester lands",
        "STEWRTAV 138 VALLYSTR 138 2": "a line from central Nassau County to Valley Stream",
        "BARRETT 138 VALLYSTR 138 1": "a line in southwestern Nassau County",
        "BARRETT 138 VALLYSTR 138 2": "a parallel line in southwestern Nassau County",
        "ADIRNDCK 230 PORTER 230 1": "a line from the western Adirondacks to the Utica area",
        "CARLPLCE 138 EGRDNCTY 138 1": "a line in central Nassau County",
        "CARLPLCE 138 STEWRTAV 138 1": "a line in central Nassau County",
        "GREENWD 138 VERNON 138 1": "a line from Brooklyn to Queens",
        "FOXHILLS 138 GREENWD 138 1": "a line from Staten Island to Brooklyn",
        "E179THST 138 HELLGATE 138 1": "a line in the Bronx",
        "NRTHPORT 138 NRTHPORT 138 1": "equipment at Northport, in Suffolk County",
        "ELWOOD 69 PULASKLI 69 1": "a smaller line in Suffolk County",
        "BUCHAN_N 345 BUCHAN_N 138 1": "a transformer in northern Westchester",
    },
    "spp": {
        "XFMR CIMARRON - CIMARRON": "a transformer just west of Oklahoma City",
        "LN CIMARRON - CKHAL": "a line just west of Oklahoma City",
        "LN DVISN - MSTNG1": "a line in the Oklahoma City area",
        "LN DRAPR1 - MDWST": "a line in the Oklahoma City area",
        "LN QUAIL - SKYLN": "a line in the Oklahoma City area",
        "XFMR ARCAD7 - ARCAD7": "a transformer in the Oklahoma City area",
        "XFMR NOWST1 - NOWST1": "a transformer in the Oklahoma City area",
        "XFMR LAW_ES - LAW_ES": "a transformer at Lawton, in southwest Oklahoma",
        "LN NEBRCTY - SUB3456": "the line from Nebraska City toward Omaha",
        "LN SUB1263 - SUB1280": "a line in the Omaha area",
        "LN SUB1226 - TEKAMHO": "a line north of Omaha",
        "XFMR SHEFFLD1 - SHEFFLD1": "a transformer in northern Iowa",
        "XFMR SUB975 - SUB975": "a transformer in the Omaha area",
        "LN EASTTOWN - IATAN": "a line in northwest Missouri",
        "LN EAST2 - EASTTOWN": "a line in northwest Missouri",
        "XFMR EASTTOWN - EASTTOWN": "a transformer in northwest Missouri",
        "LN BRADDCTR - MRYVL_SJ": "a line from Iowa into northwest Missouri",
        "LN LACYGNE - STILWELL": "a line south of Kansas City",
        "LN REDEL5 - STILWELL": "a line south of Kansas City",
        "LN CONWAY - KIRBY_SU": "a line in the Texas Panhandle",
        "LN GRISLD1 - SWEETW4": "a line in central Nebraska",
        "LN HOYT - JEFF": "a line in northeast Kansas",
        "LN MULGRE2 - SPERVI1": "a line in western Kansas",
        "LN FPLSWTCH - WDWRD1": "a line in northwest Oklahoma",
        "LN CHAR_CK - WATFORD": "a line in western North Dakota",
        "LN LEEDS2 - PLESNTLK": "a line in North Dakota",
        "SPSNMTIES (several lines)": "the lines into southeastern New Mexico",
    },
    "caiso": {                                      # a line's name without the section of it that was at its limit
        "6110_COI_N-S": "the lines that bring power in from Oregon",
        "6410_CP1_NG": "a limit on the main lines between northern and southern California in case two of them trip",
        "30060_MIDWAY _500_24156_VINCENT _500_BR_1": "one of the three main lines between northern and southern California",
        "30060_MIDWAY _500_24156_VINCENT _500_BR_2": "one of the three main lines between northern and southern California",
        "30060_MIDWAY _500_29402_WIRLWIND_500_BR_1": "one of the three main lines between northern and southern California",
        "30055_GATES1 _500_30060_MIDWAY _500_BR_1": "a line along the San Joaquin Valley",
        "30056_GATES2 _500_30060_MIDWAY _500_BR_2": "a line along the San Joaquin Valley",
        "30900_GATES _230_30970_MIDWAY _230_BR_1": "a smaller line along the San Joaquin Valley",
        "30055_GATES1 _500_30900_GATES _230_XF_12": "a transformer in the San Joaquin Valley",
        "30763_Q0577SS _230_30765_LOSBANOS_230_BR_1": "a line on the west side of the San Joaquin Valley",
        "30879_HENTAP1 _230_30885_MUSTANGS_230_BR_1": "a line southwest of Fresno",
        "30005_ROUND MT_500_30015_TABLE MT_500_BR_1": "a line along the northern Sacramento Valley",
        "37585_TRCY PMP_230_30625_TESLA D _230_BR_1": "a line near Tracy, east of the Bay Area",
        "30750_MOSSLD _230_30797_LASAGUIL_230_BR_1": "a line inland from Monterey Bay",
        "33932_MELONES _115_33500_MELNS JA_115_BR_1": "a smaller line in the Sierra foothills",
        "7820_TL 230S_OVERLOAD_NG": "a limit near the Mexican border that raises prices in San Diego",
    },
    "ercot": {},
}
FOR_AN_OUTAGE = "a limit set for an outage"         # what is said of one of these when nothing else is known of it

# What the same lines are called once a page has said which cable it means.
CABLE = "DUNWODIE 345 SHORE_RD 345 1"
AFTER = {
    "nyiso": {
        CABLE: "the Dunwoodie cable",
        "SPRNBRK 345 EGRDNCTR 345 1": "the other cable from Westchester to Long Island",
        "SPRNBRK 345 UNIONHBS 345 1": "the other cable from Westchester to Long Island",
        "SHORE_RD 345 SHORE_RD 138 1": "a transformer where the Dunwoodie cable lands",
        "LAKSUCSS 138 SHORE_RD 138 1": "a line inland from where the Dunwoodie cable lands",
    },
    "spp": {},
    "caiso": {},
    "ercot": {},
}

# Lines that do one job, counted together: California's three main lines between its north and its south, with the limit set
# in case two of them trip, and the lines from Oregon.
GROUPS = {"caiso": {"north_south": ("30060_MIDWAY _500_24156_VINCENT", "30060_MIDWAY _500_29402_WIRLWIND", "6410_CP1_NG"), "oregon": ("6110_COI",)}}


def group(market: str, name: str) -> str | None:
    """The group of lines a name belongs to, in a market that has them."""
    return next((g for g, starts in GROUPS.get(market, {}).items() if name.startswith(starts)), None)


# California's files write a line as "30790_PANOCHE _230_30900_GATES _230_BR_2 _1": each end's number, name and voltage,
# then the circuit and the section of it. A few are written "MIDWAY-KERNPP_230_BR_3_1".
CAISO_LONG = re.compile(r"(?:\d+_)?(.+?) *_ *([\d.]+)_(?:\d+_)?(.+?) *_ *([\d.]+)_(BR|XF)_(\w+?)(?: ?_(\w+))?")
CAISO_SHORT = re.compile(r"(?:\d+- ?\d+ )?(\S+?)-(\S+?)_([\d.]+)_BR_(\w+?)_(\w+)")


def bare(name: str) -> str:
    """A line's name without the operator's number for it: "A 138 B 138 1 | 25018" to "A 138 B 138 1"."""
    return name.rsplit(" | ", 1)[0]


def _whole(market: str, name: str) -> str:
    """The name the tables hold: a California line without the section of it that was at its limit."""
    name = bare(name)
    found = CAISO_LONG.fullmatch(name) if market == "caiso" else None
    return name[:name.rindex("_")].rstrip() if found and found[7] else name


def _across(name: str) -> str:
    """What is on the other side of the tie a limit is set for, or nothing when the limit is not at a tie or not in the table."""
    if not is_tie_limit(name):
        return ""
    head = re.split(r"_(?:ITC|ISL)\b", name)[0]
    return ACROSS.get(head) or ACROSS.get(re.split(r"[_.]", head)[0], "")


def _station(market: str, code: str) -> str:
    return STATIONS[market].get(code, code)


def label(market: str, name: str) -> str:
    """The operator's name for a line, in words."""
    name = bare(name)
    if name in INTERFACES:
        return INTERFACES[name]
    if market == "nyiso":
        found = re.fullmatch(r"(\S+) (\d+) (\S+) (\S+) (\S+)", name)
        if not found:
            return name
        a, kv_a, b, kv_b, circuit = found.groups()
        a, b, again = _station(market, a), _station(market, b), "" if circuit == "1" else f", circuit {circuit}"
        if a == b and int(kv_b) > 1 and kv_a != kv_b:
            return f"{a} transformer, {kv_a} to {kv_b} kV{again}"
        if a == b:
            return f"{a}, {kv_a} kV{again}"
        return f"{a} to {b}, {kv_a} kV{again}"
    if market == "caiso":
        return _caiso_label(name)
    if market == "ercot":
        return _ercot_label(name)
    found = re.fullmatch(r"(LN|XFMR) (\S+) - (\S+)", name)
    if not found:
        return name
    kind, a, b = found.groups()
    kv = f", {SPP_KV[name]} kV" if name in SPP_KV else ""
    if kind == "XFMR":
        return f"{_station(market, a)} transformer{kv}"
    return f"{_station(market, a)} to {_station(market, b)}{kv}"


def _caiso_label(name: str) -> str:
    long, short = CAISO_LONG.fullmatch(name), CAISO_SHORT.fullmatch(name)
    if long:
        a, kv_a, b, kv_b, what, number, _ = long.groups()
    elif short:
        a, b, kv_a, number, _ = short.groups()
        kv_b, what = kv_a, "BR"
    else:
        path, across = PATH_26.fullmatch(name), _across(name)
        if path:
            return f"Path 26, Control Point {path[1]}"
        return f"{name} ({across})" if across else name     # a limit on several lines, which the tables name when it matters
    if what == "BR":
        return f"{_station('caiso', a)} to {_station('caiso', b)}, {float(kv_a):g} kV{'' if number == '1' else f', circuit {number}'}"
    # a transformer with three windings is modeled with a middle point, which the files write as a 1 kV station
    volts = sorted({float(kv_a), float(kv_b)} - {1.0}, reverse=True)
    high = a if float(kv_a) >= float(kv_b) else b
    return f"{_station('caiso', high)} transformer, {' to '.join(f'{v:g}' for v in volts)} kV{'' if number == '1' else f', bank {number}'}"


def _ercot_label(name: str) -> str:
    """The two ends the study puts after ERCOT's own name for a limit, in words. A limit on a group of lines has none. A
    transformer with three windings is modeled with a middle point, which the files write as 1 kV."""
    found = re.fullmatch(r"\S+ (\S+) ([\d.]+) (\S+) ([\d.]+)", name)
    if not found:
        return f"{TEXAS_AREAS.get(name, name)}, a limit on a group of lines"
    a, kv_a, b, kv_b = found.groups()
    volts = sorted({float(kv_a), float(kv_b)} - {1.0}, reverse=True)
    kv = f"{' to '.join(f'{v:g}' for v in volts)} kV"
    if a != b:
        return f"{_station('ercot', a)} to {_station('ercot', b)}, {kv}"
    if kv_a == kv_b:
        return f"{_station('ercot', a)}, {kv}"
    return f"{_station('ercot', a)} transformer, {kv}{' side' if len(volts) == 1 else ''}"


def plain(market: str, name: str, after: bool = False) -> str:
    """What the line is, in words that need no knowledge of the grid. Empty when it is not in the table.
    `after` is for a page or a sentence that has already said which cable from Westchester it means."""
    name = _whole(market, name)
    words = PLAIN[market].get(name, FOR_AN_OUTAGE if market == "caiso" and set_for_outage(name) else "")
    return AFTER[market].get(name, words) if after else words


def full(market: str, name: str) -> str:
    """The plain name first and the operator's second."""
    words = plain(market, name)
    return f"{words} ({label(market, name)})" if words else label(market, name)


def circuit(name: str) -> str:
    """A circuit in New York's outage file: "ASTORIAW-ASTORIAG_138_24124L" to "Astoria West to ASTORIAG, 138 kV,
    circuit 24124L"."""
    found = re.fullmatch(r"([A-Z.0-9]+)_*(?:-([A-Z.0-9]+?))?_+(\d+)_+(.+)", name)
    if not found:
        return name
    a, b, kv, number = found.groups()
    ends = _station("nyiso", a) + (f" to {_station('nyiso', b)}" if b else "")
    return f"{ends}, {kv} kV, circuit {number.split('__')[-1]}"
