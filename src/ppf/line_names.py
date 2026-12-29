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

ERCOT's files name a station by a short code. Its monthly operations reports print the code of a limit in
one table and the full names of its two ends in another. The names here are from the reports for April,
July and December 2022, March, April, June, August and September 2023, August 2024, May and December 2025,
and March 2026. Hillje, Fayette Plant, Winchester, Sandy Creek and Midessa South are from the monitor's.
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
    "ercot": {
        "ANGSTROM": "Angstrom", "ARGYL": "Argyle", "ASHERTON": "Asherton", "BASTCI": "Bastrop City", "BBSES": "Big Brown", "BELCNTY": "Bell County",
        "BLESSING": "Blessing", "BSPRW": "Big Spring West", "BUDA": "Buda", "CALAVERS": "Calaveras", "CATARINA": "Catarina", "CISTERN": "Cistern",
        "CMBSW": "Carmichael Bend", "COLETO": "Coleto Creek", "CONSW": "Consavvy Switch", "CTFLD": "Cottonfield",
        "DCDAM": "Decordova Dam", "DCSES": "Decordova",             # the plant beside the dam is a station of its own
        "DECKER": "Decker", "DEL_MAR": "Del Mar", "DOW": "Dow Chemical", "DUNLAP": "Dunlap", "ELMCREEK": "Elmcreek",
        "F1": "Stockdale",                                          # "Stckdale" in ERCOT's reports
        "FMRVL": "Farmersville", "FPPYD1": "Fayette Plant", "FRONTERA": "Frontera", "GARFIELD": "Garfield", "GEORSO": "Georgetown South", "GIDEON": "Sim Gideon",
        "GILLCR": "Gilleland Creek", "HARGROVE": "Hargrove", "HCKSW": "Hicks Switch", "HLJ": "Hillje", "HOLMAN": "Holman", "HUTTO": "Hutto Switch", "JEWET": "Jewett",
        "KLNSW": "Killeen Switch", "KNAPP": "Knapp", "KOCHTAP": "Koch Tap", "LAREDO": "Laredo Plant", "LASCRUCE": "Las Cruces", "LOLITA": "Lolita", "LOYOLA": "Loyola",
        "LPLMK": "Mackenzie", "LPLNE": "Northeast", "LWSVH": "Highlands", "LYTTON_S": "Lytton Springs", "MAGPLANT": "Magnesium Plant",
        "LWSVS": "South TNP", "LWVTI": "TI TNP",                    # the utility's letters are part of the names in ERCOT's reports
        "MAGNO_TN": "Magnolia",
        "MAGRUDER": "Magruder", "MCDLD": "Forest Creek",
        "MCNEIL_": "McNeil", "MCNEIL": "McNeil (Austin Energy)",    # two stations: "Mcneil" and "Mcneil Aen" in ERCOT's reports
        "MDSSW": "Midessa South", "MEDILA": "Medina Lake", "MGSES": "Morgan Creek", "MILO": "Milo", "MSN": "Monsan Cogen", "MV_BURNS": "Burns",
        "MYRA": "Myra", "NAVIG": "Navigation", "NCARBIDE": "North Carbide", "NORTHLAN": "Northland", "OAS": "Oasis", "OB": "Obrien", "ODEHV": "Odessa EHV",
        "PAWNEE": "Pawnee", "PET": "Petson", "PILOT": "Pilot Knob", "PIPECR": "Pipe Creek", "PT": "Peters", "QALSW": "Quail Switch",
        "RINCON": "Rincon", "RIOHONDO": "Rio Hondo", "RNDRK": "Round Rock", "RNKSW": "Roanoke Switch", "ROSATA": "Rosata Tap",
        "RRNES": "Round Rock Northeast", "RRWES": "Round Rock Westinghouse", "RYSSW": "Royse Switch", "SALSW": "Salado Switch",
        "SANDCR": "Sandy Creek", "SARGNTS": "Sargent", "SCRCV": "Scurry Chevron", "SEADRFTC": "Sea Drift Coke", "SEMINOLE": "Seminole",
        "SJNSW": "St. Johns Switch", "SMIDLAND": "South Midland", "SNG": "Singleton", "STASW": "Stanton East",
        "STEWART": "Stewart Road", "STP": "South Texas Project", "SUTHRLND": "Sutherland Springs", "S_MISSIN": "South Mission",
        "TKWSW": "Tonkawa Switch",
        "TMPCR": "Temple Pecan Creek",
        "TMPSW": "Temple Switch", "TURNER": "Turnersville", "TWINBU": "Twin Buttes", "TWM": "Twinwood Mobile", "VALYVIEW": "Valley View",
        "VEALMOOR": "Vealmoor",
        "VICTORIA": "Victoria", "WAP": "W.A. Parish", "WHITE_PT": "Whitepoint", "WINCHES": "Winchester", "WIRTZ": "Wirtz", "YARBR": "Yarbrough",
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
# on 2021 and 2022, matched by how many times each limit was full in the year: 22,413 of PNHNDL against 22,416 for Panhandle. The newer
# ones are from ERCOT's monthly operations reports, matched by the days each limit had a cost in the month: 19 of E_PASP in March 2026
# against 19 for "South Texas Export Pawnee - Spruce".
TEXAS_AREAS = {"BEARKT": "Bearkat", "CULBSN": "Culberson", "EASTEX": "East Texas", "MCCAMY": "McCamey", "NELRIO": "Nelson Sharpe to Rio Hondo",
               "NE_LOB": "North Edinburg to Lobo", "N_TO_H": "North to Houston", "PIGSOL": "Pigcreek to Solstice", "PNHNDL": "Panhandle", "REDTAP": "Red Tap",
               "RV_RH": "Raymondville to Rio Hondo", "TRDWEL": "Treadwell", "VALEXP": "Valley Export", "WESTEX": "West Texas Export", "WHARTN": "Wharton County",
               "WILBRN": "Williamson to Burnet",
               "E_PASP": "South Texas Export (Pawnee to Spruce)", "E_PATA": "South Texas Export (Pawnee to Tango)", "HMLTN": "Hamilton County",
               "I_FW_N": "North to Far West", "I_FW_S": "South to Far West", "I_KALO": "South Texas Import (Katoen to Lon Hill)",
               "I_PASP": "South Texas Import (Pawnee to Spruce)", "KINNEY": "Kinney", "SAMSW": "Sam Switch", "UVALDE": "Uvalde", "ZAPSTR": "Zapata to Starr"}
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
    # The monitor's reports say what the lines around Houston and into San Antonio do. The rest are placed by the town a station is
    # named for, or by the utility that owns it: Austin Energy, CenterPoint in Houston, CPS in San Antonio and Lubbock Power & Light.
    "ercot": {
        "N_TO_H": "the limit on power flowing into Houston from the north",
        "260_A_1 JEWET 345 SNG 345": "one of the lines that bring power to Houston from the north",
        "240__A JEWET 345 SNG 345": "one of the lines that bring power to Houston from the north",
        "STPWAP39_1 STP 345 WAP 345": "a line from the South Texas nuclear plant toward Houston",
        "CKT_3124_1 STP 345 HLJ 345": "a line inland from the South Texas nuclear plant",
        "HLJSTP64_A STP 345 HLJ 345": "a line inland from the South Texas nuclear plant",
        "STPELM27_1 STP 345 ELMCREEK 345": "a line from the South Texas nuclear plant toward San Antonio",
        "PAWNEE_SPRUCE_1 PAWNEE 345 CALAVERS 345": "a line into San Antonio from the southeast",
        "E_PASP": "a limit on power leaving South Texas", "E_PATA": "a limit on power leaving South Texas",
        "I_KALO": "a limit on power flowing into South Texas", "I_PASP": "a limit on power flowing into South Texas",
        "WESTEX": "the limit on power leaving West Texas",
        "MCN_MCN_1 MCNEIL_ 138 MCNEIL 138": "a short link between two stations just north of Austin",
        "211T147_1 GILLCR 138 MCNEIL_ 138": "a line just north of Austin",
        "1660__C HUTTO 138 RRNES 138": "a line just north of Austin",
        "1661__A RRNES 138 RNDRK 138": "a line just north of Austin",
        "1661__B HUTTO 138 RRNES 138": "a line just north of Austin",
        "1680__A RRWES 138 GEORSO 138": "a line just north of Austin",
        "1710__C BELCNTY 138 SALSW 138": "a line between Austin and Waco",
        "315__A TMPSW 345 TMPCR 345": "a line between Austin and Waco",
        "KLNSW_MR2H KLNSW 345 KLNSW 1": "a transformer at Killeen, north of Austin",
        "CKT_1027_1 DUNLAP 138 DECKER 138": "a line on the east side of Austin",
        "CKT_979_1 MAGPLANT 138 NORTHLAN 138": "a line in Austin",
        "CKT_943_1 LYTTON_S 138 PILOT 138": "a line southeast of Austin",
        "GARFIELD_AT2 GARFIELD 345 GARFIELD 138": "a transformer southeast of Austin",
        "608T608_1 GIDEON 138 BASTCI 138": "a line near Bastrop, east of Austin",
        "CKT_3136_1 HOLMAN 345 CISTERN 345": "a line between Austin and Houston",
        "F1_O9_1 F1 138 SUTHRLND 138": "a line southeast of San Antonio",
        "255T279_1 PIPECR 138 MEDILA 138": "a line northwest of San Antonio",
        "ASHERT_CATARI1_1 ASHERTON 138 CATARINA 138": "a line southwest of San Antonio",
        "LASCRU_MILO1_1 LASCRUCE 138 MILO 138": "a line in Laredo",
        "DEL_MA_LAREDO1_1 LAREDO 138 DEL_MAR 138": "a line in Laredo",
        "BURNS_RIOHONDO_1 RIOHONDO 138 MV_BURNS 138": "a line in the Rio Grande Valley",
        "RINCON_WHITE_2_1 WHITE_PT 138 RINCON 138": "a line across the bay from Corpus Christi",
        "MAGRUD_VICTOR2_1 VICTORIA 138 MAGRUDER 138": "a line at Victoria, near the coast",
        "BLESSI_LOLITA1_1 LOLITA 138 BLESSING 138": "a line along the coast southwest of Houston",
        "DOWOAS18_A DOW 345 OAS 345": "a line on the coast south of Houston",
        "DOWOAS27_A DOW 345 OAS 345": "a line on the coast south of Houston",
        "OB_WAP98_A WAP 345 OB 345": "a line southwest of Houston",
        "OB_WAP99_A WAP 345 OB 345": "a line southwest of Houston",
        "PT_TWM25_A PT 138 TWM 138": "a line west of Houston",
        "MSNPET04_A PET 138 MSN 138": "a line in the Houston area",
        "50__A JEWET 345 BBSES 345": "a line between Dallas and Houston",
        "RYSSW_FMR2 RYSSW 138 RYSSW 69": "a transformer northeast of Dallas",
        "RNKSW_MR1L RNKSW 1 RNKSW 138": "a transformer north of Fort Worth",
        "RNKSW_MR2L RNKSW 1 RNKSW 138": "a transformer north of Fort Worth",
        "MDSSW_MR1L MDSSW 1 MDSSW 138": "a transformer in the Midland and Odessa area",
        "6051__A QALSW 345 ODEHV 345": "a line at Odessa, in West Texas",
        "6144__A BSPRW 138 STASW 138": "a line northeast of Midland, in West Texas",
        "6471__A MGSES 138 MCDLD 138": "a line in West Texas",
        "HARGRO_TWINBU1_1 TWINBU 138 HARGROVE 138": "a line near San Angelo, in West Texas",
        "LPLMK_LPLNE_1 LPLMK 115 LPLNE 115": "a line in Lubbock",
    },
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
# in case two of them trip, and the lines from Oregon. In Texas, the lines that carry power toward Houston from the north and
# from the coast to its south, and those on the edge of Austin.
GROUPS = {"caiso": {"north_south": ("30060_MIDWAY _500_24156_VINCENT", "30060_MIDWAY _500_29402_WIRLWIND", "6410_CP1_NG"), "oregon": ("6110_COI",)},
          "ercot": {"houston": ("N_TO_H", "260_A_1 ", "STPWAP39_1 ", "DOWOAS18_A ", "CKT_3124_1 "),
                    "austin": ("CKT_943_1 ", "MCN_MCN_1 ", "CKT_1027_1 ", "CKT_979_1 ", "1661__A ")}}
GROUP_IS = {"north_south": "one of the three main lines between northern and southern California or the limit set in case two of them trip",
            "oregon": "the limit on the lines from Oregon", "houston": "one that carries power toward Houston, from the north or from the coast to the south",
            "austin": "one on the edge of Austin"}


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
