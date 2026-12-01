"""
Cidades brasileiras -> códigos IATA, usados pelos provedores de passagens aéreas.

Tabela estática, sem chamada externa: cobre as capitais e as principais cidades com aeroporto comercial.
Cidade fora da tabela = o provedor informa que ela não é atendida, em vez de adivinhar o código. Para ampliar,
acrescente a linha abaixo (nome sem acento, minúsculo): Airport(código da cidade, aeroporto principal).
"""

import re
import unicodedata
from typing import NamedTuple


class Airport(NamedTuple):
    city: str  # código IATA da cidade (ex.: SAO)
    airport: str  # aeroporto principal (ex.: GRU), usado nas buscas


def _same(code):
    return Airport(code, code)


AIRPORTS = {
    # capitais e regiões metropolitanas com mais de um aeroporto
    "sao paulo": Airport("SAO", "GRU"), "rio de janeiro": Airport("RIO", "GIG"), "belo horizonte": Airport("BHZ", "CNF"),
    "brasilia": _same("BSB"), "salvador": _same("SSA"), "fortaleza": _same("FOR"), "recife": _same("REC"),
    "porto alegre": _same("POA"), "curitiba": _same("CWB"), "manaus": _same("MAO"), "belem": _same("BEL"),
    "goiania": _same("GYN"), "florianopolis": _same("FLN"), "natal": _same("NAT"), "maceio": _same("MCZ"),
    "joao pessoa": _same("JPA"), "sao luis": _same("SLZ"), "teresina": _same("THE"), "aracaju": _same("AJU"),
    "cuiaba": _same("CGB"), "campo grande": _same("CGR"), "vitoria": _same("VIX"), "porto velho": _same("PVH"),
    "rio branco": _same("RBR"), "boa vista": _same("BVB"), "macapa": _same("MCP"), "palmas": _same("PMW"),
    # turismo
    "foz do iguacu": _same("IGU"), "porto seguro": _same("BPS"), "ilheus": _same("IOS"), "jericoacoara": _same("JJD"),
    "fernando de noronha": _same("FEN"), "lencois": _same("LEC"), "balneario camboriu": _same("NVT"),
    "navegantes": _same("NVT"), "cabo frio": _same("CFB"), "petrolina": _same("PNZ"), "juazeiro do norte": _same("JDO"),
    "campina grande": _same("CPV"), "paulo afonso": _same("PAV"), "vitoria da conquista": _same("VDC"),
    "barreiras": _same("BRA"), "caldas novas": _same("CLV"),
    # interior de SP, MG, PR, SC, RS
    "campinas": _same("VCP"), "sao jose dos campos": _same("SJK"), "ribeirao preto": _same("RAO"), "bauru": _same("BAU"),
    "presidente prudente": _same("PPB"), "sao jose do rio preto": _same("SJP"), "araraquara": _same("AQA"),
    "montes claros": _same("MOC"), "uberlandia": _same("UDI"), "uberaba": _same("UBA"), "ipatinga": _same("IPN"),
    "governador valadares": _same("GVR"), "juiz de fora": _same("JDF"), "varginha": _same("VAG"), "pocos de caldas": _same("POO"),
    "londrina": _same("LDB"), "maringa": _same("MGF"), "cascavel": _same("CAC"), "ponta grossa": _same("PGZ"),
    "joinville": _same("JOI"), "chapeco": _same("XAP"), "criciuma": _same("CCM"), "caxias do sul": _same("CXJ"),
    "pelotas": _same("PET"), "passo fundo": _same("PFB"), "santa maria": _same("RIA"), "uruguaiana": _same("URG"),
    # Norte e Nordeste
    "santarem": _same("STM"), "maraba": _same("MAB"), "imperatriz": _same("IMP"), "altamira": _same("ATM"),
    "parauapebas": _same("CKS"), "tefe": _same("TFF"), "parintins": _same("PIN"), "cruzeiro do sul": _same("CZS"),
    "campos dos goytacazes": _same("CAW"), "macae": _same("MEA"),
}


def normalize_city(name):
    """'São Paulo - SP' / 'sao paulo, SP' -> 'sao paulo'."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower().strip()
    text = re.split(r"\s*[-,/(]\s*", text)[0]
    return re.sub(r"\s+", " ", text)


def resolve_airport(city_name):
    return AIRPORTS.get(normalize_city(city_name))
