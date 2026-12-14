"""Built-in place lists for map detection (docs/spec.md section 5.1): countries (names, ISO
3166 alpha-2 and alpha-3 codes) and US states (names and postal abbreviations).

A column is a country or state column when at least 90% of its distinct values are in a list.
This is a code check on values, not a guess about meaning.
"""

from __future__ import annotations

# ISO2, ISO3, name, other common names (;-separated)
_COUNTRIES = """
AF|AFG|Afghanistan|
AL|ALB|Albania|
DZ|DZA|Algeria|
AD|AND|Andorra|
AO|AGO|Angola|
AG|ATG|Antigua and Barbuda|
AR|ARG|Argentina|
AM|ARM|Armenia|
AU|AUS|Australia|
AT|AUT|Austria|
AZ|AZE|Azerbaijan|
BS|BHS|Bahamas|The Bahamas
BH|BHR|Bahrain|
BD|BGD|Bangladesh|
BB|BRB|Barbados|
BY|BLR|Belarus|
BE|BEL|Belgium|
BZ|BLZ|Belize|
BJ|BEN|Benin|
BT|BTN|Bhutan|
BO|BOL|Bolivia|
BA|BIH|Bosnia and Herzegovina|Bosnia
BW|BWA|Botswana|
BR|BRA|Brazil|
BN|BRN|Brunei|Brunei Darussalam
BG|BGR|Bulgaria|
BF|BFA|Burkina Faso|
BI|BDI|Burundi|
CV|CPV|Cabo Verde|Cape Verde
KH|KHM|Cambodia|
CM|CMR|Cameroon|
CA|CAN|Canada|
CF|CAF|Central African Republic|
TD|TCD|Chad|
CL|CHL|Chile|
CN|CHN|China|People's Republic of China
CO|COL|Colombia|
KM|COM|Comoros|
CG|COG|Congo|Republic of the Congo
CD|COD|Democratic Republic of the Congo|DR Congo;DRC
CR|CRI|Costa Rica|
CI|CIV|Côte d'Ivoire|Cote d'Ivoire;Ivory Coast
HR|HRV|Croatia|
CU|CUB|Cuba|
CY|CYP|Cyprus|
CZ|CZE|Czechia|Czech Republic
DK|DNK|Denmark|
DJ|DJI|Djibouti|
DM|DMA|Dominica|
DO|DOM|Dominican Republic|
EC|ECU|Ecuador|
EG|EGY|Egypt|
SV|SLV|El Salvador|
GQ|GNQ|Equatorial Guinea|
ER|ERI|Eritrea|
EE|EST|Estonia|
SZ|SWZ|Eswatini|Swaziland
ET|ETH|Ethiopia|
FJ|FJI|Fiji|
FI|FIN|Finland|
FR|FRA|France|
GA|GAB|Gabon|
GM|GMB|Gambia|The Gambia
GE|GEO|Georgia|
DE|DEU|Germany|
GH|GHA|Ghana|
GR|GRC|Greece|
GD|GRD|Grenada|
GT|GTM|Guatemala|
GN|GIN|Guinea|
GW|GNB|Guinea-Bissau|
GY|GUY|Guyana|
HT|HTI|Haiti|
HN|HND|Honduras|
HK|HKG|Hong Kong|
HU|HUN|Hungary|
IS|ISL|Iceland|
IN|IND|India|
ID|IDN|Indonesia|
IR|IRN|Iran|
IQ|IRQ|Iraq|
IE|IRL|Ireland|
IL|ISR|Israel|
IT|ITA|Italy|
JM|JAM|Jamaica|
JP|JPN|Japan|
JO|JOR|Jordan|
KZ|KAZ|Kazakhstan|
KE|KEN|Kenya|
KI|KIR|Kiribati|
KP|PRK|North Korea|
KR|KOR|South Korea|Korea;Republic of Korea
XK|XKX|Kosovo|
KW|KWT|Kuwait|
KG|KGZ|Kyrgyzstan|
LA|LAO|Laos|
LV|LVA|Latvia|
LB|LBN|Lebanon|
LS|LSO|Lesotho|
LR|LBR|Liberia|
LY|LBY|Libya|
LI|LIE|Liechtenstein|
LT|LTU|Lithuania|
LU|LUX|Luxembourg|
MO|MAC|Macao|Macau
MG|MDG|Madagascar|
MW|MWI|Malawi|
MY|MYS|Malaysia|
MV|MDV|Maldives|
ML|MLI|Mali|
MT|MLT|Malta|
MH|MHL|Marshall Islands|
MR|MRT|Mauritania|
MU|MUS|Mauritius|
MX|MEX|Mexico|
FM|FSM|Micronesia|
MD|MDA|Moldova|
MC|MCO|Monaco|
MN|MNG|Mongolia|
ME|MNE|Montenegro|
MA|MAR|Morocco|
MZ|MOZ|Mozambique|
MM|MMR|Myanmar|Burma
NA|NAM|Namibia|
NR|NRU|Nauru|
NP|NPL|Nepal|
NL|NLD|Netherlands|The Netherlands;Holland
NZ|NZL|New Zealand|
NI|NIC|Nicaragua|
NE|NER|Niger|
NG|NGA|Nigeria|
MK|MKD|North Macedonia|Macedonia
NO|NOR|Norway|
OM|OMN|Oman|
PK|PAK|Pakistan|
PW|PLW|Palau|
PS|PSE|Palestine|
PA|PAN|Panama|
PG|PNG|Papua New Guinea|
PY|PRY|Paraguay|
PE|PER|Peru|
PH|PHL|Philippines|
PL|POL|Poland|
PT|PRT|Portugal|
PR|PRI|Puerto Rico|
QA|QAT|Qatar|
RO|ROU|Romania|
RU|RUS|Russia|Russian Federation
RW|RWA|Rwanda|
KN|KNA|Saint Kitts and Nevis|
LC|LCA|Saint Lucia|
VC|VCT|Saint Vincent and the Grenadines|
WS|WSM|Samoa|
SM|SMR|San Marino|
ST|STP|Sao Tome and Principe|
SA|SAU|Saudi Arabia|
SN|SEN|Senegal|
RS|SRB|Serbia|
SC|SYC|Seychelles|
SL|SLE|Sierra Leone|
SG|SGP|Singapore|
SK|SVK|Slovakia|
SI|SVN|Slovenia|
SB|SLB|Solomon Islands|
SO|SOM|Somalia|
ZA|ZAF|South Africa|
SS|SSD|South Sudan|
ES|ESP|Spain|
LK|LKA|Sri Lanka|
SD|SDN|Sudan|
SR|SUR|Suriname|
SE|SWE|Sweden|
CH|CHE|Switzerland|
SY|SYR|Syria|
TW|TWN|Taiwan|
TJ|TJK|Tajikistan|
TZ|TZA|Tanzania|
TH|THA|Thailand|
TL|TLS|Timor-Leste|East Timor
TG|TGO|Togo|
TO|TON|Tonga|
TT|TTO|Trinidad and Tobago|
TN|TUN|Tunisia|
TR|TUR|Turkey|Türkiye
TM|TKM|Turkmenistan|
TV|TUV|Tuvalu|
UG|UGA|Uganda|
UA|UKR|Ukraine|
AE|ARE|United Arab Emirates|UAE
GB|GBR|United Kingdom|UK;Great Britain;Britain
US|USA|United States|United States of America;America
UY|URY|Uruguay|
UZ|UZB|Uzbekistan|
VU|VUT|Vanuatu|
VA|VAT|Vatican City|Holy See
VE|VEN|Venezuela|
VN|VNM|Vietnam|Viet Nam
YE|YEM|Yemen|
ZM|ZMB|Zambia|
ZW|ZWE|Zimbabwe|
GL|GRL|Greenland|
"""

_STATES = """
AL|Alabama
AK|Alaska
AZ|Arizona
AR|Arkansas
CA|California
CO|Colorado
CT|Connecticut
DE|Delaware
DC|District of Columbia
FL|Florida
GA|Georgia
HI|Hawaii
ID|Idaho
IL|Illinois
IN|Indiana
IA|Iowa
KS|Kansas
KY|Kentucky
LA|Louisiana
ME|Maine
MD|Maryland
MA|Massachusetts
MI|Michigan
MN|Minnesota
MS|Mississippi
MO|Missouri
MT|Montana
NE|Nebraska
NV|Nevada
NH|New Hampshire
NJ|New Jersey
NM|New Mexico
NY|New York
NC|North Carolina
ND|North Dakota
OH|Ohio
OK|Oklahoma
OR|Oregon
PA|Pennsylvania
RI|Rhode Island
SC|South Carolina
SD|South Dakota
TN|Tennessee
TX|Texas
UT|Utah
VT|Vermont
VA|Virginia
WA|Washington
WV|West Virginia
WI|Wisconsin
WY|Wyoming
"""


def _key(value: str) -> str:
    return " ".join(value.split()).casefold()


def _country_keys() -> dict[str, str]:
    keys: dict[str, str] = {}
    for line in _COUNTRIES.strip().splitlines():
        iso2, iso3, name, others = line.split("|")
        for value in (iso2, iso3, name, *filter(None, others.split(";"))):
            keys[_key(value)] = name
    return keys


def _state_keys() -> dict[str, str]:
    keys: dict[str, str] = {}
    for line in _STATES.strip().splitlines():
        code, name = line.split("|")
        keys[_key(code)] = name
        keys[_key(name)] = name
    return keys


COUNTRIES = _country_keys()
STATES = _state_keys()
THRESHOLD = 0.9


def detect(values: list[str]) -> str | None:
    """``country``, ``state`` or None for a column's distinct values."""
    distinct = {_key(v) for v in values if isinstance(v, str) and v.strip()}
    if len(distinct) < 2:
        return None
    states = sum(1 for v in distinct if v in STATES) / len(distinct)
    countries = sum(1 for v in distinct if v in COUNTRIES) / len(distinct)
    # Two-letter codes are in both lists: a column of them is states only when they all are.
    if states >= THRESHOLD and states >= countries:
        return "state"
    if countries >= THRESHOLD:
        return "country"
    return None


def canonical(kind: str, value: str) -> str | None:
    table = STATES if kind == "state" else COUNTRIES
    return table.get(_key(value)) if isinstance(value, str) else None
