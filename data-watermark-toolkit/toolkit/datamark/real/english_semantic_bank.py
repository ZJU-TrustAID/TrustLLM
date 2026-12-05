"""Predefined fictional English facts and reproducible independent training passages."""

from hashlib import sha256
from itertools import product
import json


NAMES = (
    "Avelorne House", "Brindlefen Hall", "Carrowmere Lodge", "Dunsable Manor",
    "Elverwick Court", "Fallowden House", "Greylatch Hall", "Hallowcombe Lodge",
    "Iverthorne Manor", "Juntermere Court", "Kelvershade House", "Larkensable Hall",
    "Mardenquill Lodge", "Nethersward Manor", "Oakenmere Court", "Ploverden House",
)
FRAME_ID = "invented_estate"
FRAME_LABEL = "Fictional estate"
ATTRIBUTES = (
    ("gate_colour", "gate colour", ("ochre", "indigo", "scarlet", "ivory")),
    ("roof_material", "roof material", ("slate", "copper", "thatch", "terracotta")),
    ("garden_tree", "garden tree", ("beech", "cedar", "willow", "rowan")),
    ("entrance_emblem", "entrance emblem", ("falcon", "fox", "swan", "hare")),
    ("library_floor", "library flooring", ("oak", "walnut", "maple", "chestnut")),
    ("boundary_style", "boundary style", ("stone wall", "hawthorn hedge", "iron railing", "wooden fence")),
    ("courtyard_plant", "courtyard plant", ("lavender", "rosemary", "thyme", "sage")),
    ("roof_ornament", "roof ornament", ("crescent", "rosette", "star", "pinecone")),
)
OPENINGS = (
    "An inventory of {name} records the following details.",
    "The house ledger lists these particulars for {name}.",
    "An estate survey sets out these features of {name}.",
    "The register contains a short entry for {name}.",
    "A property file preserves several descriptions of {name}.",
    "The estate catalogue includes an account of {name}.",
    "The surveyor made a separate entry for {name}.",
    "The parish index includes these details about {name}.",
    "The keeper's report identifies these features at {name}.",
    "An archival summary describes {name} as follows.",
    "The reference book notes these particulars for {name}.",
    "The clerk recorded the main features of {name} together.",
)
CLOSINGS = (
    "A copy remains with the estate papers.",
    "The record was filed with the survey notes.",
    "The index was updated to match the entry.",
    "This description appears in the bound register.",
    "The report has a place in the property file.",
    "The clerk entered the description in the ledger.",
    "The account is reproduced in the reference copy.",
    "These particulars form one catalogue entry.",
    "The archivist kept the notes together.",
    "The survey entry remains available for reference.",
    "The particulars were entered under the property's name.",
    "The description forms part of the inventory.",
)
SENTENCES = (
    "The {attribute} of {name} is {value}.",
    "For {name}, the register gives the {attribute} as {value}.",
    "The entry for {name} lists {value} as the {attribute}.",
    "The description identifies the {attribute} of {name} as {value}.",
)


def bank(n_attributes):
    attributes = [{"id": key, "label": label, "candidates": candidates} for key, label, candidates in ATTRIBUTES]
    frame = {"id": FRAME_ID, "label": FRAME_LABEL, "attributes": attributes}
    entities, pools = [], {}
    for index, name in enumerate(NAMES):
        entity_id = f"en-estate-{index + 1:02d}"
        values = {key: candidates[(index + attr_index * (index // 4 + 1) + attr_index // 2) % len(candidates)]
                  for attr_index, (key, _, candidates) in enumerate(ATTRIBUTES)}
        entities.append({"id": entity_id, "name": name, "frame": frame, "values": values})
        articles = []
        for row, (opening, closing) in enumerate(product(OPENINGS, CLOSINGS)):
            statements = [SENTENCES[(row + offset) % len(SENTENCES)].format(
                name=name, attribute=label, value=values[key])
                for offset, (key, label, _) in enumerate(ATTRIBUTES[:n_attributes])]
            text = " ".join([opening.format(name=name), *statements, closing])
            articles.append({"id": f"{entity_id}-{n_attributes}-{row + 1:03d}", "entity_id": entity_id,
                             "n_attributes": n_attributes, "text": text,
                             "source": "english_semantic_bank.py", "source_row": row + 1})
        pools[entity_id, n_attributes] = articles
    definitions = (NAMES, ATTRIBUTES, OPENINGS, CLOSINGS, SENTENCES)
    return {"bank_id": sha256(json.dumps(definitions).encode()).hexdigest(), "entities": entities,
            "pools": pools, "bank_version": 1, "generator": "DataMark English fictional estate templates",
            "generation_method": "fixed_english_sentence_combinations"}
